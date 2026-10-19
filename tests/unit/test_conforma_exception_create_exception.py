"""Tests for conforma-exception create_exception.py."""

from __future__ import annotations

import json
import runpy
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest
import yaml

import conforma_context_ops
import create_exception as ce


MOCK_TEMPLATES = {
    "categories": {
        "hermetic_build": {
            "display_name": "Non-hermetic build",
            "common": True,
            "matches_rules": ["hermetic_task.hermetic"],
            "workflow": [
                {"step": "rhoaieng_approval_jira", "track": "exception_approval"},
                {"step": "psx_exception_jira", "track": "exception_approval", "project": "PSX"},
                {"step": "exception_merge_request", "track": "exception_approval"},
            ],
            "find_examples": {"jira_search": "https://example.com/jira"},
            "example_tickets": [{"jira": "https://redhat.atlassian.net/browse/PSX-1102"}],
        },
        "sbom_package_sources": {
            "display_name": "External package source in SBOM",
            "common": True,
            "matches_rules": ["sbom_spdx.allowed_package_sources:*"],
            "workflow": [
                {"step": "rhoaieng_approval_jira", "track": "exception_approval"},
            ],
        },
        "rare_category": {
            "display_name": "Rare exception",
            "common": False,
            "workflow": [],
        },
        "other": {
            "display_name": "Other",
            "is_catch_all": True,
            "workflow": [
                {"step": "psx_exception_jira", "track": "exception_approval", "project": "PSX"},
            ],
        },
    }
}

MOCK_CATALOG = {"rules": [{"code": "hermetic_task.hermetic"}, {"code": "sbom_spdx.allowed_package_sources"}]}


class TestListExceptionTypes:
    def test_returns_common_categories_only_by_default(self):
        mock_file = MagicMock()
        mock_file.__enter__ = MagicMock(return_value=mock_file)
        mock_file.__exit__ = MagicMock(return_value=False)

        with (
            patch("builtins.open", return_value=mock_file),
            patch(
                "yaml.safe_load",
                side_effect=[MOCK_TEMPLATES, MOCK_CATALOG],
            ),
        ):
            result = ce.list_exception_types(show_all=False)

        assert "common" in result
        assert result["common_count"] == 2
        assert result["non_common_count"] == 1
        assert result["total_catalog_rules"] == 2
        assert result["conforma_rules_url"] == "https://conforma.dev/docs/policy/release_policy.html"
        assert "non_common" not in result
        assert "catch_all" not in result

        common_ids = {entry["id"] for entry in result["common"]}
        assert common_ids == {"hermetic_build", "sbom_package_sources"}
        assert all("workflow_summary" in entry for entry in result["common"])
        assert all("links" in entry for entry in result["common"])

    def test_show_all_includes_non_common_and_catch_all(self):
        mock_file = MagicMock()
        mock_file.__enter__ = MagicMock(return_value=mock_file)
        mock_file.__exit__ = MagicMock(return_value=False)

        with (
            patch("builtins.open", return_value=mock_file),
            patch(
                "yaml.safe_load",
                side_effect=[MOCK_TEMPLATES, MOCK_CATALOG],
            ),
        ):
            result = ce.list_exception_types(show_all=True)

        assert "non_common" in result
        assert "catch_all" in result
        assert result["catch_all"]["id"] == "other"
        assert result["catch_all"]["is_catch_all"] is True
        assert "interactive" in result["catch_all"]["display_name"]
        non_common_ids = {entry["id"] for entry in result["non_common"]}
        assert non_common_ids == {"rare_category"}

    def test_handles_missing_catalog_file(self):
        mock_file = MagicMock()
        mock_file.__enter__ = MagicMock(return_value=mock_file)
        mock_file.__exit__ = MagicMock(return_value=False)

        with (
            patch("builtins.open", return_value=mock_file),
            patch("yaml.safe_load", return_value=MOCK_TEMPLATES),
            patch("pathlib.Path.is_file", return_value=False),
        ):
            result = ce.list_exception_types()

        assert result["total_catalog_rules"] == 0


class TestRunScript:
    def test_parses_json_stdout(self):
        script_output = {"valid": True, "workflow_steps": []}
        completed = MagicMock()
        completed.returncode = 0
        completed.stdout = json.dumps(script_output)
        completed.stderr = ""

        with patch("create_exception.subprocess.run", return_value=completed) as mock_run:
            result = ce.run_script("validate_inputs.py", ["--dry-run"])

        mock_run.assert_called_once()
        call_args = mock_run.call_args[0][0]
        assert call_args[0] == sys.executable
        assert str(ce.SCRIPTS_DIR / "validate_inputs.py") in call_args[1]
        assert "--dry-run" in call_args
        assert result == script_output

    def test_nonzero_returncode_adds_script_error(self):
        completed = MagicMock()
        completed.returncode = 1
        completed.stdout = json.dumps({"valid": False})
        completed.stderr = "validation failed"

        with patch("create_exception.subprocess.run", return_value=completed):
            result = ce.run_script("validate_inputs.py", [])

        assert result["_script_error"] == "validation failed"
        assert result["_returncode"] == 1

    def test_invalid_json_falls_back_to_raw_output(self):
        completed = MagicMock()
        completed.returncode = 0
        completed.stdout = "not json"
        completed.stderr = "some stderr"

        with patch("create_exception.subprocess.run", return_value=completed):
            result = ce.run_script("some_script.py", ["--flag"])

        assert result["raw_stdout"] == "not json"
        assert result["raw_stderr"] == "some stderr"


class TestContextIntegration:
    """Tests for context-based parameter discovery in main()."""

    def _setup_run(self, tmp_path):
        """Create a run directory with context.yaml."""
        run_dir = tmp_path / "20260703-120000"
        run_dir.mkdir()

        context = {
            "application": {"release": "rhoai-3.5-ea.2", "version": "3.5-ea.2"},
            "environment": "prod",
            "run": {"run_dir": conforma_context_ops.contract_home(run_dir)},
            "steps": {},
        }
        context_path = run_dir / "context.yaml"
        context_path.write_text(yaml.dump(context), encoding="utf-8")

        work_dir = tmp_path / ".conforma"
        work_dir.mkdir(exist_ok=True)
        active_link = work_dir / ".conforma-active"
        active_link.symlink_to(run_dir)

        return run_dir, work_dir

    def test_resolves_environment_and_version_from_context(self, tmp_path, monkeypatch):
        """Context provides environment and rhoai_version when not on CLI."""
        run_dir, work_dir = self._setup_run(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr(
            "sys.argv",
            [
                "create_exception.py",
                "--rule",
                "hermetic_task.hermetic",
                "--components",
                "odh-mlflow-v3-5-ea-2",
                "--effective-until-date",
                "2027-06-01",
                "--dry-run",
            ],
        )

        mock_validation = {
            "valid": True,
            "workflow_steps": [],
            "workflow_category": "hermetic_build",
            "effective_until": "2027-06-01T00:00:00Z",
            "is_self_service": False,
            "requires_approval": True,
            "component_names": ["odh-mlflow-v3-5-ea-2"],
            "errors": [],
            "warnings": [],
        }
        with patch.object(ce, "run_script", return_value=mock_validation) as mock_run:
            rc = ce.main()

        assert rc == 0
        first_call_args = mock_run.call_args_list[0][0]
        assert first_call_args[0] == "validate_inputs.py"
        cli_args = first_call_args[1]
        assert "--environment" in cli_args
        env_idx = cli_args.index("--environment")
        assert cli_args[env_idx + 1] == "prod"

    def test_no_context_requires_environment(self, tmp_path, monkeypatch):
        """Without context and without --environment, main() exits with error."""
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr(
            "sys.argv",
            [
                "create_exception.py",
                "--rule",
                "hermetic_task.hermetic",
                "--components",
                "odh-mlflow-v3-5",
                "--rhoai-version",
                "rhoai-3.5",
                "--effective-until-date",
                "2027-06-01",
                "--dry-run",
            ],
        )

        with pytest.raises(SystemExit):
            ce.main()


class TestCreateExceptionHelpers:
    def test_reference_title_uses_existing_stage(self):
        result = {"stages": {"psx_exception_jira": {"ticket_url": "https://jira/PSX-1", "summary": "Existing"}}}
        assert ce._get_reference_title(result, "https://jira/PSX-1") == "Existing"

    @pytest.mark.parametrize("url, expected", [("", None), ("https://jira/no-key", None)])
    def test_reference_title_handles_missing_or_unparseable_url(self, url, expected):
        assert ce._get_reference_title({}, url) is expected

    @pytest.mark.parametrize(
        ("completed", "expected"),
        [
            (MagicMock(returncode=0, stdout='{"fields": {"summary": "From fields"}}'), "From fields"),
            (MagicMock(returncode=0, stdout='{"summary": "Top level"}'), "Top level"),
            (MagicMock(returncode=0, stdout='{"fields": {}}'), None),
            (MagicMock(returncode=1, stdout="{}"), None),
        ],
    )
    def test_reference_title_fetches_ticket(self, completed, expected):
        with patch("create_exception.subprocess.run", return_value=completed):
            assert ce._get_reference_title({}, "https://jira/browse/PSX-42") == expected

    @pytest.mark.parametrize(
        "error", [subprocess.TimeoutExpired("acli", 15), json.JSONDecodeError("bad", "", 0), FileNotFoundError()]
    )
    def test_reference_title_ignores_fetch_errors(self, error):
        with patch("create_exception.subprocess.run", side_effect=error):
            assert ce._get_reference_title({}, "https://jira/browse/PSX-42") is None

    def test_summarise_workflow_covers_plan_and_approval_labels(self):
        steps = [
            {"step": "rhoaieng_remediation_jira", "track": "remediation_plan"},
            {"step": "rhoaieng_approval_jira"},
            {"step": "prodsec_form_submission"},
            {"step": "psx_exception_jira", "project": "OCPEXCEPT"},
            {"step": "exception_merge_request", "self_service": True},
            {"step": "unknown", "track": "remediation_plan"},
        ]
        summary = ce._summarise_workflow(steps, has_violation_report=False)
        assert summary == (
            "Plan: Remediation (RHOAIENG Jira) -> unknown | "
            "Senior Management approval (RHOAIENG Jira) -> ProdSec exception form (user submits pre-fill URL) "
            "-> OCPEXCEPT Jira -> GitLab Merge Request (self-service)"
        )
        assert ce._summarise_workflow([]) == "Plan: Violation Report (RHOAIENG Jira)"

    def test_extract_example_links_covers_searches_and_fallback_urls(self):
        result = ce._extract_example_links(
            {
                "find_examples": {"jira_search": "jira-search", "gitlab_mr_search": "mr-search"},
                "example_tickets": [
                    {"jira": "https://jira/browse/PSX-4", "mr": "https://gitlab/merge_requests/8"},
                    {"jira": "plain-jira", "mr": "plain-mr"},
                ],
            }
        )
        assert result == {
            "jira": [
                {"label": "Search Jira", "url": "jira-search"},
                {"label": "PSX-4", "url": "https://jira/browse/PSX-4"},
                {"label": "plain-jira", "url": "plain-jira"},
            ],
            "gitlab_mrs": [
                {"label": "Search Merge Requests", "url": "mr-search"},
                {"label": "!8", "url": "https://gitlab/merge_requests/8"},
                {"label": "plain-mr", "url": "plain-mr"},
            ],
        }

    def test_helper_empty_parts_and_empty_example_entries(self):
        assert ce._summarise_workflow([{"step": "only-plan", "track": "remediation_plan"}]).startswith("Plan:")
        assert ce._extract_example_links({"example_tickets": [{}, {"jira": None, "mr": None}]}) == {
            "jira": [],
            "gitlab_mrs": [],
        }


def _set_main_args(monkeypatch, *extra):
    monkeypatch.setattr(
        ce.conforma_context_ops, "discover_run_dir", lambda _value: (_ for _ in ()).throw(FileNotFoundError())
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "create_exception.py",
            "--environment",
            "prod",
            "--rhoai-version",
            "rhoai-3.5",
            "--rule",
            "rule.name",
            "--components",
            "component-a,component-b",
            *extra,
        ],
    )


def _run_main(monkeypatch, validation, results, extra=()):
    _set_main_args(monkeypatch, *extra)
    import component_catalog_ops

    monkeypatch.setattr(component_catalog_ops, "ensure_catalog_repo", lambda: {"ok": True})

    def run_script(name, _args):
        if name == "validate_inputs.py":
            return validation
        if name in results:
            return results[name]
        if name == "verify_auth.py":
            return {"passed": True, "checks": []}
        return {"status": "completed"}

    monkeypatch.setattr(ce, "run_script", run_script)


def _valid_validation(workflow_steps=None, **overrides):
    data = {
        "valid": True,
        "workflow_steps": workflow_steps or [],
        "workflow_category": "hermetic_build",
        "effective_until": "2027-06-01T00:00:00Z",
        "is_self_service": False,
        "warnings": [],
    }
    data.update(overrides)
    return data


class TestMainCoverage:
    def test_list_exception_types_cli_path(self, monkeypatch, capsys):
        _set_main_args(monkeypatch, "--list-exception-types", "--all")
        with patch.object(ce, "list_exception_types", return_value={"ok": True}) as listed:
            assert ce.main() == 0
        listed.assert_called_once_with(show_all=True)
        assert json.loads(capsys.readouterr().out) == {"ok": True}

    def test_module_entry_point(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["create_exception.py", "--list-exception-types"])
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_path(str(ce.__file__), run_name="__main__")
        assert exc_info.value.code == 0
        assert json.loads(capsys.readouterr().out)["common_count"] >= 0

    def test_validation_failure_prints_errors(self, monkeypatch, capsys):
        _run_main(monkeypatch, {"valid": False, "errors": ["bad input"]}, {})
        assert ce.main() == 1
        captured = capsys.readouterr()
        assert "Validation failed" in captured.err
        assert "bad input" in captured.err

    def test_explicit_missing_run_directory_is_fatal(self, monkeypatch):
        _set_main_args(monkeypatch)
        monkeypatch.setattr(
            ce.conforma_context_ops, "discover_run_dir", lambda _value: (_ for _ in ()).throw(FileNotFoundError())
        )
        sys.argv.insert(1, "--run-dir")
        sys.argv.insert(2, "/missing/run")
        with pytest.raises(FileNotFoundError):
            ce.main()

    def test_missing_required_argument_is_rejected(self, monkeypatch):
        _set_main_args(monkeypatch)
        sys.argv.remove("--rule")
        sys.argv.remove("rule.name")
        with pytest.raises(SystemExit):
            ce.main()

    def test_catalog_setup_failure_is_warning(self, monkeypatch, capsys):
        _set_main_args(monkeypatch)
        import component_catalog_ops

        monkeypatch.setattr(
            component_catalog_ops, "ensure_catalog_repo", lambda: (_ for _ in ()).throw(RuntimeError("catalog down"))
        )
        monkeypatch.setattr(
            ce,
            "run_script",
            lambda name, _args: (
                _valid_validation()
                if name == "validate_inputs.py"
                else {"passed": True, "checks": []}
                if name == "verify_auth.py"
                else {"status": "done"}
            ),
        )
        assert ce.main() == 0
        assert "catalog setup failed" in capsys.readouterr().err

    def test_context_with_cli_version_and_no_workflow_category(self, tmp_path, monkeypatch):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        context = {"application": {"version": "3.5"}, "environment": "prod"}
        (run_dir / "context.yaml").write_text(yaml.dump(context), encoding="utf-8")
        monkeypatch.setattr(ce.conforma_context_ops, "discover_run_dir", lambda _value: run_dir)
        monkeypatch.setattr(ce.conforma_context_ops, "load", lambda _run_dir: context)
        monkeypatch.setattr(
            ce.conforma_context_ops, "resolve_arg", lambda args, name, _context, _key: getattr(args, name)
        )
        monkeypatch.setattr(
            ce,
            "run_script",
            lambda name, _args: (
                _valid_validation(workflow_category=None)
                if name == "validate_inputs.py"
                else {"passed": True, "checks": []}
                if name == "verify_auth.py"
                else {"status": "done"}
            ),
        )
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "create_exception.py",
                "--environment",
                "prod",
                "--rhoai-version",
                "rhoai-3.5",
                "--rule",
                "rule",
                "--components",
                "component",
            ],
        )
        assert ce.main() == 0

    @pytest.mark.parametrize("extra", [(), ("--dry-run",)])
    def test_auth_push_only_warning_continues(self, monkeypatch, capsys, extra):
        validation = _valid_validation()
        results = {"verify_auth.py": {"passed": False, "checks": [{"check": "glab_push_access", "passed": False}]}}
        _run_main(monkeypatch, validation, results, extra)
        assert ce.main() == 0
        captured = capsys.readouterr()
        assert "No push access" in captured.err or "No direct push access" in captured.err

    def test_auth_failure_stops(self, monkeypatch, capsys):
        validation = _valid_validation()
        results = {"verify_auth.py": {"passed": False, "checks": [{"check": "jira", "passed": False}]}}
        _run_main(monkeypatch, validation, results)
        assert ce.main() == 1
        assert "Authentication check failed" in capsys.readouterr().err

    def test_dry_run_with_all_optional_arguments_and_output(self, monkeypatch, tmp_path):
        output = tmp_path / "nested" / "result.json"
        validation = _valid_validation(warnings=["check this"], workflow_steps=[])
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
        }
        _run_main(
            monkeypatch,
            validation,
            results,
            (
                "--dry-run",
                "--effective-until-date",
                "2027-06-01",
                "--violation-jira-url",
                "https://jira/VIOL-1",
                "--remediation-jira-url",
                "https://jira/REM-1",
                "--approval-jira-url",
                "https://jira/APP-1",
                "--fix-target-version",
                "rhoai-3.6",
                "--prodsec-ticket-url",
                "https://jira/PSX-1",
                "--link-to",
                "RHAI-1",
                "--summary-context",
                "context",
                "--exception-scope",
                "scope",
                "--exception-risk",
                "risk",
                "--exception-remediation",
                "remedy",
                "--exception-impact",
                "impact",
                "--justification",
                "dev_preview",
                "--authorized-party",
                "manager",
                "--spreadsheet-url",
                "sheet",
                "--vendor-tag",
                "AMD",
                "--related-psx",
                "PSX-2",
                "--jira-components",
                "Component",
                "--image-ref",
                "sha256:abc",
                "--policy-selection",
                "choice=yes",
                "--output",
                str(output),
            ),
        )
        assert ce.main() == 0
        data = json.loads(output.read_text(encoding="utf-8"))
        assert data["summary"]["dry_run"] is True
        assert data["stages"]["link"]["status"] == "skipped"

    def test_violation_ticket_creation_failure(self, monkeypatch, capsys):
        validation = _valid_validation()
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
            "create_jira_ticket.py": {"status": "failed", "error": "no ticket"},
        }
        _run_main(monkeypatch, validation, results)
        assert ce.main() == 1
        assert "Failed to create RHAI violation report ticket" in capsys.readouterr().err

    @pytest.mark.parametrize(
        ("step", "message"),
        [
            ({"step": "rhoaieng_remediation_jira"}, "Failed to create RHAI remediation ticket"),
            ({"step": "rhoaieng_approval_jira"}, "Failed to create RHAI approval ticket"),
            ({"step": "psx_exception_jira"}, "Failed to create PSX ticket"),
            ({"step": "exception_merge_request"}, "Failed to create GitLab MR"),
        ],
    )
    def test_each_generated_workflow_failure_stops(self, monkeypatch, capsys, step, message):
        script = "create_gitlab_mr.py" if step["step"] == "exception_merge_request" else "create_jira_ticket.py"
        validation = _valid_validation(workflow_steps=[step])
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
            script: {"status": "failed", "error": "boom"},
        }
        _run_main(monkeypatch, validation, results, ("--violation-jira-url", "https://jira/VIOL-FAIL", "--dry-run"))
        assert ce.main() == 1
        assert message in capsys.readouterr().err

    def test_provided_stages_skip_creation(self, monkeypatch):
        steps = [
            {"step": "rhoaieng_remediation_jira"},
            {"step": "rhoaieng_approval_jira"},
            {"step": "prodsec_form_submission"},
            {"step": "psx_exception_jira"},
        ]
        validation = _valid_validation(workflow_steps=steps)
        _run_main(
            monkeypatch,
            validation,
            {"verify_auth.py": {"passed": True, "checks": []}},
            (
                "--violation-jira-url",
                "https://jira/VIOL-3",
                "--remediation-jira-url",
                "https://jira/REM-3",
                "--approval-jira-url",
                "https://jira/APP-3",
                "--prodsec-ticket-url",
                "https://jira/PSX-3",
                "--dry-run",
            ),
        )
        import preflight_check

        monkeypatch.setattr(
            preflight_check,
            "check_rhoaieng_approval_status",
            lambda _url: {"approved": True, "status": "Closed", "resolution": "Approved", "key": "APP-3"},
        )
        assert ce.main() == 0

    def test_generated_workflow_forwards_all_optional_arguments(self, monkeypatch):
        steps = [
            {"step": "rhoaieng_remediation_jira"},
            {"step": "rhoaieng_approval_jira", "default_assignee": "manager"},
            {"step": "psx_exception_jira", "project": "OCPEXCEPT"},
            {"step": "exception_merge_request"},
        ]
        validation = _valid_validation(workflow_steps=steps)
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
            "create_jira_ticket.py": {"status": "completed", "ticket_url": "https://jira/TICKET-4"},
            "create_gitlab_mr.py": {"status": "completed", "mr_url": "https://gitlab/mr/4"},
        }
        _run_main(
            monkeypatch,
            validation,
            results,
            (
                "--dry-run",
                "--fix-target-version",
                "rhoai-3.6",
                "--jira-components",
                "Component",
                "--link-to",
                "RHAI-4",
                "--summary-context",
                "context",
                "--vendor-tag",
                "AMD",
                "--spreadsheet-url",
                "sheet",
                "--image-ref",
                "sha256:abc",
                "--policy-selection",
                "decision=choice",
                "--exception-scope",
                "scope",
                "--exception-risk",
                "risk",
                "--exception-remediation",
                "remedy",
                "--exception-impact",
                "impact",
                "--justification",
                "dev_preview",
                "--authorized-party",
                "manager",
                "--psx-url",
                "https://jira/PSX-4",
            ),
        )
        assert ce.main() == 0

    def test_implicit_jira_tickets_use_rhai_project(self, monkeypatch):
        steps = [
            {"step": "rhoaieng_remediation_jira"},
            {"step": "rhoaieng_approval_jira"},
        ]
        validation = _valid_validation(workflow_steps=steps)
        jira_calls = []

        _set_main_args(monkeypatch, "--dry-run")
        import component_catalog_ops

        monkeypatch.setattr(component_catalog_ops, "ensure_catalog_repo", lambda: {"ok": True})

        def run_script(name, script_args):
            if name == "validate_inputs.py":
                return validation
            if name == "verify_auth.py":
                return {"passed": True, "checks": []}
            if name == "create_jira_ticket.py":
                jira_calls.append(script_args)
                return {"status": "completed", "ticket_url": f"https://jira/TICKET-{len(jira_calls)}"}
            return {"status": "completed"}

        monkeypatch.setattr(ce, "run_script", run_script)

        assert ce.main() == 0
        assert [args[args.index("--purpose") + 1] for args in jira_calls] == [
            "violation_report",
            "remediation",
            "approval",
        ]
        assert all(args[args.index("--project") + 1] == "RHAI" for args in jira_calls)

    @pytest.mark.parametrize("step_name", ["rhoaieng_remediation_jira", "psx_exception_jira"])
    def test_non_dry_run_generated_ticket_without_url_continues(self, monkeypatch, step_name):
        validation = _valid_validation(workflow_steps=[{"step": step_name}])
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
            "create_jira_ticket.py": {"status": "completed"},
        }
        _run_main(monkeypatch, validation, results, ("--violation-jira-url", "https://jira/VIOL-NO-URL"))
        assert ce.main() == 0

    def test_approval_gate_approved_continues(self, monkeypatch):
        validation = _valid_validation(workflow_steps=[{"step": "rhoaieng_approval_jira"}])
        _run_main(
            monkeypatch,
            validation,
            {
                "verify_auth.py": {"passed": True, "checks": []},
            },
            ("--approval-jira-url", "https://jira/APP-7"),
        )
        import preflight_check

        monkeypatch.setattr(
            preflight_check,
            "check_rhoaieng_approval_status",
            lambda _url: {"approved": True, "status": "Closed", "resolution": "Approved", "key": "APP-7"},
        )
        assert ce.main() == 0

    def test_approval_gate_blocks_without_override(self, monkeypatch):
        validation = _valid_validation(workflow_steps=[{"step": "rhoaieng_approval_jira"}])
        _run_main(
            monkeypatch,
            validation,
            {
                "verify_auth.py": {"passed": True, "checks": []},
                "create_jira_ticket.py": {"status": "completed", "ticket_url": "https://jira/APP-5"},
            },
        )
        import preflight_check

        monkeypatch.setattr(
            preflight_check,
            "check_rhoaieng_approval_status",
            lambda _url: {"approved": False, "status": "Open", "resolution": None, "key": "APP-5"},
        )
        assert ce.main() == 1

    def test_approval_gate_can_be_overridden(self, monkeypatch):
        validation = _valid_validation(workflow_steps=[{"step": "rhoaieng_approval_jira"}])
        _run_main(
            monkeypatch,
            validation,
            {
                "verify_auth.py": {"passed": True, "checks": []},
                "create_jira_ticket.py": {"status": "completed", "ticket_url": "https://jira/APP-6"},
            },
            ("--skip-approval-gate",),
        )
        import preflight_check

        monkeypatch.setattr(
            preflight_check,
            "check_rhoaieng_approval_status",
            lambda _url: {"approved": False, "status": "Open", "resolution": None, "key": "APP-6"},
        )
        assert ce.main() == 0

    @pytest.mark.parametrize("form_error", [None, ValueError("invalid form")])
    def test_prodsec_form_paths(self, monkeypatch, capsys, form_error):
        validation = _valid_validation(workflow_steps=[{"step": "prodsec_form_submission"}])
        _run_main(monkeypatch, validation, {"verify_auth.py": {"passed": True, "checks": []}}, ("--dry-run",))
        form = MagicMock()
        form.validate_config.return_value = ["warning"]
        if form_error:
            form.generate_prefill_url.side_effect = form_error
        else:
            form.generate_prefill_url.return_value = "https://forms/prefill"
        with patch.dict(sys.modules, {"fill_prodsec_form": form}):
            assert ce.main() == (1 if form_error else 0)
        captured = capsys.readouterr()
        if form_error:
            assert "Failed to generate ProdSec form URL" in captured.err
        else:
            assert "prefill" in captured.out

    def test_prodsec_form_non_dry_run_returns_for_user_action(self, monkeypatch, capsys):
        validation = _valid_validation(workflow_steps=[{"step": "prodsec_form_submission"}])
        _run_main(monkeypatch, validation, {"verify_auth.py": {"passed": True, "checks": []}})
        form = MagicMock()
        form.validate_config.return_value = ["warning"]
        form.generate_prefill_url.return_value = "https://forms/prefill"
        with patch.dict(sys.modules, {"fill_prodsec_form": form}):
            assert ce.main() == 0
        captured = capsys.readouterr()
        assert "PRODSEC FORM" in captured.err
        assert "FORM WARNING" in captured.err

    def test_prodsec_form_without_warnings(self, monkeypatch, capsys):
        validation = _valid_validation(workflow_steps=[{"step": "prodsec_form_submission"}])
        _run_main(monkeypatch, validation, {"verify_auth.py": {"passed": True, "checks": []}}, ("--dry-run",))
        form = MagicMock()
        form.validate_config.return_value = []
        form.generate_prefill_url.return_value = "https://forms/clean"
        with patch.dict(sys.modules, {"fill_prodsec_form": form}):
            assert ce.main() == 0
        assert "clean" in capsys.readouterr().out

    def test_workflow_generated_tickets_and_merge_request_link(self, monkeypatch):
        steps = [
            {"step": "rhoaieng_remediation_jira", "track": "remediation_plan"},
            {"step": "rhoaieng_approval_jira", "default_assignee": "manager"},
            {"step": "psx_exception_jira", "project": "OCPEXCEPT"},
            {"step": "exception_merge_request", "self_service": True},
        ]
        validation = _valid_validation(workflow_steps=steps, is_self_service=True)
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
            "create_jira_ticket.py": {"status": "completed", "ticket_url": "https://jira/TICKET-1"},
            "create_gitlab_mr.py": {"status": "completed", "mr_url": "https://gitlab/mr/1"},
            "link_artifacts.py": {"status": "linked"},
        }
        _run_main(
            monkeypatch,
            validation,
            results,
            (
                "--link-to",
                "RHAI-1",
                "--summary-context",
                "ctx",
                "--vendor-tag",
                "AMD",
                "--spreadsheet-url",
                "sheet",
                "--image-ref",
                "sha256:x",
                "--policy-selection",
                "a=b",
                "--justification",
                "dev_preview",
                "--exception-scope",
                "scope",
                "--exception-risk",
                "risk",
                "--exception-remediation",
                "remedy",
                "--exception-impact",
                "impact",
                "--authorized-party",
                "manager",
                "--dry-run",
            ),
        )
        assert ce.main() == 0

    def test_provided_approval_and_merge_request_links_artifacts(self, monkeypatch):
        steps = [{"step": "exception_merge_request"}]
        validation = _valid_validation(workflow_steps=steps)
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
            "create_gitlab_mr.py": {"status": "completed", "mr_url": "https://gitlab/mr/2"},
            "link_artifacts.py": {"status": "linked"},
        }
        _run_main(
            monkeypatch,
            validation,
            results,
            (
                "--violation-jira-url",
                "https://jira/VIOL-2",
                "--remediation-jira-url",
                "https://jira/REM-2",
                "--approval-jira-url",
                "https://jira/APP-2",
                "--prodsec-ticket-url",
                "https://jira/PSX-2",
                "--related-psx",
                "PSX-3",
                "--link-to",
                "RHAI-2",
            ),
        )
        assert ce.main() == 0

    @pytest.mark.parametrize("script_name", ["create_jira_ticket.py", "create_gitlab_mr.py"])
    def test_generated_workflow_failure_stops(self, monkeypatch, capsys, script_name):
        step = {
            "step": "exception_merge_request" if script_name == "create_gitlab_mr.py" else "rhoaieng_remediation_jira"
        }
        validation = _valid_validation(workflow_steps=[step])
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
            script_name: {"status": "failed", "error": "boom"},
        }
        _run_main(monkeypatch, validation, results)
        assert ce.main() == 1
        assert "Failed to" in capsys.readouterr().err

    def test_summary_and_catalog_empty_branches(self):
        assert ce._summarise_workflow([], has_violation_report=False) == ""
        mock_file = MagicMock()
        mock_file.__enter__ = MagicMock(return_value=mock_file)
        mock_file.__exit__ = MagicMock(return_value=False)
        with (
            patch("builtins.open", return_value=mock_file),
            patch("yaml.safe_load", return_value={"categories": {"rare": {"display_name": "Rare", "workflow": []}}}),
            patch("pathlib.Path.is_file", return_value=False),
        ):
            assert "catch_all" not in ce.list_exception_types(show_all=True)

    def test_context_without_version_reaches_required_argument_error(self, tmp_path, monkeypatch):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        context = {"application": {}, "environment": "prod"}
        monkeypatch.setattr(ce.conforma_context_ops, "discover_run_dir", lambda _value: run_dir)
        monkeypatch.setattr(ce.conforma_context_ops, "load", lambda _run_dir: context)
        monkeypatch.setattr(
            ce.conforma_context_ops, "resolve_arg", lambda args, name, _context, _key: getattr(args, name)
        )
        monkeypatch.setattr(
            sys, "argv", ["create_exception.py", "--environment", "prod", "--rule", "rule", "--components", "component"]
        )
        with pytest.raises(SystemExit):
            ce.main()

    def test_generated_steps_without_urls_cover_optional_false_paths(self, monkeypatch):
        steps = [
            {"step": "rhoaieng_remediation_jira"},
            {"step": "rhoaieng_approval_jira"},
            {"step": "psx_exception_jira"},
            {"step": "exception_merge_request"},
            {"step": "after-mr"},
        ]
        validation = _valid_validation(workflow_steps=steps)
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
            "create_jira_ticket.py": {"status": "completed"},
            "create_gitlab_mr.py": {"status": "completed", "mr_url": "https://gitlab/mr/no-options"},
        }
        _run_main(monkeypatch, validation, results, ("--dry-run",))
        assert ce.main() == 0

    def test_merge_request_reference_title_and_link_without_optional_urls(self, monkeypatch):
        validation = _valid_validation(workflow_steps=[{"step": "exception_merge_request"}])
        results = {
            "verify_auth.py": {"passed": True, "checks": []},
            "create_gitlab_mr.py": {"status": "completed", "mr_url": "https://gitlab/mr/title"},
            "link_artifacts.py": {"status": "linked"},
        }
        _run_main(monkeypatch, validation, results)
        monkeypatch.setattr(ce, "_get_reference_title", lambda *_args: "Reference title")
        assert ce.main() == 0

    def test_prodsec_form_non_dry_run_without_warnings(self, monkeypatch, capsys):
        validation = _valid_validation(workflow_steps=[{"step": "prodsec_form_submission"}])
        _run_main(monkeypatch, validation, {"verify_auth.py": {"passed": True, "checks": []}})
        form = MagicMock()
        form.validate_config.return_value = []
        form.generate_prefill_url.return_value = "https://forms/clean-non-dry"
        with patch.dict(sys.modules, {"fill_prodsec_form": form}):
            assert ce.main() == 0
        assert "FORM WARNING" not in capsys.readouterr().err
