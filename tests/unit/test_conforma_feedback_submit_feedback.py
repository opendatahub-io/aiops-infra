"""Tests for skills/conforma-feedback/scripts/submit_feedback.py."""

from __future__ import annotations

import sys
import runpy
from pathlib import Path
from unittest.mock import patch

import pytest

_SKILL_SCRIPTS = str(Path(__file__).resolve().parent.parent.parent / "skills" / "conforma-feedback" / "scripts")
if _SKILL_SCRIPTS not in sys.path:
    sys.path.insert(0, _SKILL_SCRIPTS)

import submit_feedback  # noqa: E402


_GITHUB_REMOTE = {
    "platform": "github",
    "host": "github.com",
    "repo_path": "opendatahub-io/aiops-infra",
    "url": "https://github.com/opendatahub-io/aiops-infra",
}

_GITLAB_REMOTE = {
    "platform": "gitlab",
    "host": "gitlab.example.com",
    "repo_path": "team/project",
    "url": "https://gitlab.example.com/team/project",
}


class TestDetect:
    def test_delegates_to_git_ops(self):
        with patch.object(submit_feedback.git_ops, "detect_remote", return_value=_GITHUB_REMOTE) as mock:
            result = submit_feedback.detect(cwd="/some/path", remote="upstream")

        mock.assert_called_once_with(cwd="/some/path", remote="upstream")
        assert result == _GITHUB_REMOTE

    def test_error_passthrough(self):
        with patch.object(
            submit_feedback.git_ops,
            "detect_remote",
            return_value={"error": "not a git repo"},
        ):
            result = submit_feedback.detect()

        assert "error" in result


class TestLoadingAndClassification:
    def test_load_template_and_known_patterns(self):
        assert submit_feedback._load_template()["title_template"]
        assert submit_feedback._load_known_patterns()

    def test_load_known_patterns_missing_file(self):
        with patch("pathlib.Path.exists", return_value=False):
            assert submit_feedback._load_known_patterns() == []

    @pytest.mark.parametrize(
        ("exception_type", "message", "script", "classified"),
        [
            ("FileNotFoundError", "query.py disappeared", "component_catalog_ops.py", True),
            ("RuntimeError", "QUERY.PY disappeared", "component_catalog_ops.py", True),
            ("FileNotFoundError", "Policy dir not found", "other.py", False),
            ("RuntimeError", "File not found CSV", "fetch_csv_reports.py", True),
            ("KeyError", "Failed to parse response", "github_ops.py", True),
            ("TypeError", "Failed to parse response", "github_ops.py", True),
            ("JSONDecodeError", "Invalid JSON output", "cli_runner.py", True),
            ("RuntimeError", "git fetch failed: remote unreachable", "manage_exceptions.py", True),
            ("ReleaseDataError", "rhai-release-data.yaml failed schema validation", "fetch_csv_reports.py", True),
            ("FileNotFoundError", "Target file not found", "create_gitlab_mr.py", True),
            ("ValueError", "query.py disappeared", "component_catalog_ops.py", False),
            ("FileNotFoundError", "unrelated", "component_catalog_ops.py", False),
            ("FileNotFoundError", "query.py disappeared", "other.py", False),
        ],
    )
    def test_classify_error_matching_and_nonmatching_cases(self, exception_type, message, script, classified):
        result = submit_feedback.classify_error(
            exception_type=exception_type,
            error_message=message,
            script_path=script,
        )
        assert result["classified"] is classified

    def test_classify_error_uses_pattern_defaults(self):
        pattern = {"id": "custom", "exception_type": ["RuntimeError"]}
        with patch.object(submit_feedback, "_load_known_patterns", return_value=[pattern]):
            result = submit_feedback.classify_error(
                exception_type="RuntimeError", error_message="anything", script_path="script.py"
            )
        assert result == {
            "classified": True,
            "pattern_id": "custom",
            "affected_skill": "*",
            "severity": "major",
            "title_hint": "",
            "notes": "",
        }


class TestCheckIssues:
    def test_github_dispatch(self):
        with patch.object(
            submit_feedback.github_ops,
            "check_issues_enabled",
            return_value={"enabled": True},
        ) as mock:
            result = submit_feedback.check_issues("org/repo", "github")

        mock.assert_called_once_with("org/repo")
        assert result == {"enabled": True}

    def test_gitlab_dispatch(self):
        with patch.object(
            submit_feedback.gitlab_ops,
            "check_issues_enabled",
            return_value={"enabled": True},
        ) as mock:
            result = submit_feedback.check_issues("group/repo", "gitlab", host="gitlab.example.com")

        mock.assert_called_once_with("group/repo", instance_url="gitlab.example.com")
        assert result == {"enabled": True}

    def test_unsupported_platform(self):
        result = submit_feedback.check_issues("repo", "bitbucket")
        assert "error" in result
        assert "Unsupported" in result["error"]


class TestSearchExisting:
    def test_github_success_maps_issue_fields(self):
        with patch.object(
            submit_feedback.github_ops,
            "search_issues",
            return_value={"issues": [{"number": 2}], "total": 1},
        ) as mock:
            result = submit_feedback.search_existing("org/repo", "github", ["bug"], "crash", "ignored")
        mock.assert_called_once_with("org/repo", labels=["bug"], title_keywords="crash")
        assert result == {"matches": [{"number": 2}], "total": 1}

    def test_github_success_uses_defaults_for_missing_fields(self):
        with patch.object(submit_feedback.github_ops, "search_issues", return_value={}):
            assert submit_feedback.search_existing("org/repo", "github") == {"matches": [], "total": 0}

    def test_github_error_passthrough(self):
        error = {"error": "API unavailable"}
        with patch.object(submit_feedback.github_ops, "search_issues", return_value=error):
            assert submit_feedback.search_existing("org/repo", "github") == error

    def test_non_github_returns_empty_result(self):
        assert submit_feedback.search_existing("group/project", "gitlab") == {"matches": [], "total": 0}


class TestGatherContext:
    def test_bug_report(self):
        with patch.object(submit_feedback, "detect", return_value=_GITHUB_REMOTE):
            result = submit_feedback.gather_context(
                skill_name="conforma-exception",
                issue_type="bug",
                summary="MR creation fails",
                expected="MR should be created",
                actual="Script crashes with KeyError",
                error_output="KeyError: 'branch'",
                severity="major",
                additional_context="Using RHOAI 3.5",
            )

        assert "error" not in result
        assert result["title"] == "[conforma-feedback] bug: MR creation fails"
        assert "conforma-exception" in result["body"]
        assert "KeyError" in result["body"]
        assert "conforma" in result["labels"]
        assert "conforma-skill" in result["labels"]
        assert "bug" in result["labels"]
        assert "enhancement" not in result["labels"]
        assert result["platform"] == "github"
        assert result["repo_path"] == "opendatahub-io/aiops-infra"

    def test_enhancement_request(self):
        with patch.object(submit_feedback, "detect", return_value=_GITHUB_REMOTE):
            result = submit_feedback.gather_context(
                skill_name="conforma-analyze",
                issue_type="enhancement",
                summary="Add CSV export",
                expected="CSV export option",
                actual="No export available",
            )

        assert "enhancement" in result["labels"]
        assert "bug" not in result["labels"]
        assert "conforma" in result["labels"]

    def test_defaults_for_optional_fields(self):
        with patch.object(submit_feedback, "detect", return_value=_GITHUB_REMOTE):
            result = submit_feedback.gather_context(
                skill_name="conforma-docs",
                issue_type="bug",
                summary="Missing docs",
                expected="Docs exist",
                actual="404 page",
            )

        assert "N/A" in result["body"]
        assert result["python_version"]
        assert result["os_info"]

    def test_detect_error_propagates(self):
        with patch.object(submit_feedback, "detect", return_value={"error": "not a git repo"}):
            result = submit_feedback.gather_context(
                skill_name="test",
                issue_type="bug",
                summary="test",
                expected="test",
                actual="test",
            )

        assert "error" in result

    def test_gitlab_platform(self):
        with patch.object(submit_feedback, "detect", return_value=_GITLAB_REMOTE):
            result = submit_feedback.gather_context(
                skill_name="test",
                issue_type="bug",
                summary="test",
                expected="test",
                actual="test",
            )

        assert result["platform"] == "gitlab"
        assert result["host"] == "gitlab.example.com"


class TestSubmit:
    def test_github_dispatch(self):
        with patch.object(
            submit_feedback.github_ops,
            "create_issue",
            return_value={"issue_url": "https://github.com/org/repo/issues/1", "issue_number": 1},
        ) as mock:
            result = submit_feedback.submit(
                "org/repo",
                "github",
                "Title",
                "Body",
                labels=["bug"],
            )

        mock.assert_called_once_with("org/repo", "Title", "Body", labels=["bug"])
        assert result["issue_url"] == "https://github.com/org/repo/issues/1"

    def test_gitlab_dispatch(self):
        with patch.object(
            submit_feedback.gitlab_ops,
            "create_issue",
            return_value={"issue_url": "https://gitlab.example.com/g/r/-/issues/5", "issue_iid": 5},
        ) as mock:
            result = submit_feedback.submit(
                "g/r",
                "gitlab",
                "Title",
                "Body",
                labels=["bug"],
                host="gitlab.example.com",
            )

        mock.assert_called_once_with(
            "g/r",
            "Title",
            "Body",
            labels=["bug"],
            instance_url="gitlab.example.com",
        )
        assert result["issue_iid"] == 5

    def test_unsupported_platform(self):
        result = submit_feedback.submit("repo", "bitbucket", "Title", "Body")
        assert "error" in result


class TestFromError:
    def test_remote_error_is_returned(self):
        error = {"error": "not a repository"}
        with patch.object(submit_feedback, "detect", return_value=error):
            assert (
                submit_feedback.from_error(
                    skill_name="skill",
                    workflow_step="step",
                    script_path="script.py",
                    error_type="RuntimeError",
                    error_message="boom",
                )
                == error
            )

    def test_full_error_context_and_root_cause(self):
        with patch.object(submit_feedback, "detect", return_value=_GITLAB_REMOTE):
            result = submit_feedback.from_error(
                skill_name="conforma-analyze",
                workflow_step="scan",
                script_path="scripts/check.py",
                error_type="RuntimeError",
                error_message="boom",
                traceback="Traceback here",
                reproduction_command="python check.py",
                severity="critical",
                root_cause="A dependency changed",
                title_hint="custom hint",
            )
        assert result["title"] == "[infra] conforma-analyze: custom hint"
        assert "Root Cause Analysis" in result["body"]
        assert "A dependency changed" in result["body"]
        assert "Traceback here" in result["body"]
        assert result["labels"][-1] == "bug"
        assert result["platform"] == "gitlab"

    def test_error_defaults_and_no_root_cause(self):
        with patch.object(submit_feedback, "detect", return_value=_GITHUB_REMOTE):
            result = submit_feedback.from_error(
                skill_name="skill",
                workflow_step="step",
                script_path="script.py",
                error_type="KeyError",
                error_message="missing",
            )
        assert result["title"] == "[infra] skill: KeyError"
        assert "Root Cause Analysis" not in result["body"]


class TestParseArgs:
    def test_detect_defaults(self):
        args = submit_feedback.parse_args(["detect"])
        assert args.command == "detect"
        assert args.remote == "origin"
        assert args.cwd is None

    def test_check_issues(self):
        args = submit_feedback.parse_args(
            [
                "check-issues",
                "--repo-path",
                "org/repo",
                "--platform",
                "github",
            ]
        )
        assert args.command == "check-issues"
        assert args.repo_path == "org/repo"
        assert args.platform == "github"

    def test_gather_context_required_fields(self):
        args = submit_feedback.parse_args(
            [
                "gather-context",
                "--skill-name",
                "conforma-exception",
                "--type",
                "bug",
                "--summary",
                "It broke",
                "--expected",
                "It works",
                "--actual",
                "It crashed",
            ]
        )
        assert args.skill_name == "conforma-exception"
        assert args.issue_type == "bug"
        assert args.severity == "major"

    def test_gather_context_all_fields(self):
        args = submit_feedback.parse_args(
            [
                "gather-context",
                "--skill-name",
                "test",
                "--type",
                "enhancement",
                "--summary",
                "Add feature",
                "--expected",
                "Feature exists",
                "--actual",
                "No feature",
                "--error-output",
                "none",
                "--severity",
                "minor",
                "--additional-context",
                "Extra info",
            ]
        )
        assert args.issue_type == "enhancement"
        assert args.severity == "minor"
        assert args.additional_context == "Extra info"

    def test_submit_with_labels(self):
        args = submit_feedback.parse_args(
            [
                "submit",
                "--repo-path",
                "org/repo",
                "--platform",
                "github",
                "--title",
                "Bug",
                "--body",
                "Details",
                "--label",
                "bug",
                "--label",
                "conforma",
            ]
        )
        assert args.labels == ["bug", "conforma"]

    def test_invalid_type_rejected(self):
        with pytest.raises(SystemExit):
            submit_feedback.parse_args(
                [
                    "gather-context",
                    "--skill-name",
                    "test",
                    "--type",
                    "invalid",
                    "--summary",
                    "s",
                    "--expected",
                    "e",
                    "--actual",
                    "a",
                ]
            )

    def test_invalid_severity_rejected(self):
        with pytest.raises(SystemExit):
            submit_feedback.parse_args(
                [
                    "gather-context",
                    "--skill-name",
                    "test",
                    "--type",
                    "bug",
                    "--summary",
                    "s",
                    "--expected",
                    "e",
                    "--actual",
                    "a",
                    "--severity",
                    "blocker",
                ]
            )

    @pytest.mark.parametrize(
        "argv",
        [
            ["detect", "--remote", "upstream", "--cwd", "/tmp/repo"],
            ["check-issues", "--repo-path", "g/r", "--platform", "gitlab", "--host", "gitlab.example"],
            ["classify-error", "--exception-type", "KeyError", "--error-message", "bad", "--script-path", "x.py"],
            [
                "from-error",
                "--skill-name",
                "s",
                "--workflow-step",
                "w",
                "--script-path",
                "x.py",
                "--error-type",
                "E",
                "--error-message",
                "m",
                "--root-cause",
                "r",
                "--title-hint",
                "h",
            ],
            [
                "search-existing",
                "--repo-path",
                "g/r",
                "--platform",
                "github",
                "--label",
                "bug",
                "--title-keywords",
                "oops",
                "--host",
                "h",
            ],
            ["submit", "--repo-path", "g/r", "--platform", "gitlab", "--title", "t", "--body", "b", "--host", "h"],
        ],
    )
    def test_remaining_commands_parse(self, argv):
        assert submit_feedback.parse_args(argv).command in {
            "detect",
            "check-issues",
            "classify-error",
            "from-error",
            "search-existing",
            "submit",
        }


class TestMain:
    @pytest.mark.parametrize(
        ("command", "result"),
        [
            ("detect", _GITHUB_REMOTE),
            ("check-issues", {"enabled": True}),
            ("gather-context", {"title": "t"}),
            ("classify-error", {"classified": False}),
            ("from-error", {"title": "t"}),
            ("search-existing", {"matches": [], "total": 0}),
            ("submit", {"issue_url": "https://example.test/1"}),
        ],
    )
    def test_dispatches_and_prints_json(self, command, result, capsys):
        with (
            patch.object(submit_feedback, "parse_args") as parse,
            patch.object(submit_feedback, "detect", return_value=result),
            patch.object(submit_feedback, "check_issues", return_value=result),
            patch.object(submit_feedback, "gather_context", return_value=result),
            patch.object(submit_feedback, "classify_error", return_value=result),
            patch.object(submit_feedback, "from_error", return_value=result),
            patch.object(submit_feedback, "search_existing", return_value=result),
            patch.object(submit_feedback, "submit", return_value=result),
        ):
            parse.return_value = type(
                "Args",
                (),
                {
                    "command": command,
                    "cwd": None,
                    "remote": "origin",
                    "repo_path": "repo",
                    "platform": "github",
                    "host": None,
                    "skill_name": "skill",
                    "issue_type": "bug",
                    "summary": "summary",
                    "expected": "expected",
                    "actual": "actual",
                    "error_output": "N/A",
                    "severity": "major",
                    "additional_context": "N/A",
                    "exception_type": "RuntimeError",
                    "error_type": "RuntimeError",
                    "error_message": "error",
                    "script_path": "script.py",
                    "workflow_step": "step",
                    "traceback": "N/A",
                    "reproduction_command": "N/A",
                    "root_cause": None,
                    "title_hint": None,
                    "title_keywords": None,
                    "labels": None,
                    "title": "title",
                    "body": "body",
                },
            )()
            submit_feedback.main([command])
        assert capsys.readouterr().out.strip() == __import__("json").dumps(result, indent=2)

    def test_unknown_command_exits(self, capsys):
        args = type("Args", (), {"command": "unknown"})()
        with patch.object(submit_feedback, "parse_args", return_value=args), pytest.raises(SystemExit):
            submit_feedback.main([])
        assert "Unknown command" in capsys.readouterr().out

    def test_script_entrypoint_executes_main(self, capsys):
        with (
            patch.object(submit_feedback.git_ops, "detect_remote", return_value=_GITHUB_REMOTE),
            patch.object(sys, "argv", ["submit_feedback.py", "detect"]),
        ):
            runpy.run_path(str(Path(submit_feedback.__file__).resolve()), run_name="__main__")
        assert "github" in capsys.readouterr().out
