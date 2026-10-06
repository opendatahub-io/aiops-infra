"""Tests for conforma-exception list_exceptions.py formatting helpers."""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

import conforma_context_ops

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent

# Load list_exceptions without pulling in manage_exceptions' heavy deps.
# Temporarily inject a mock only during module loading, then restore.
_orig_manage = sys.modules.get("manage_exceptions")
_had_manage = "manage_exceptions" in sys.modules
if _orig_manage is None:
    sys.modules["manage_exceptions"] = MagicMock()

_spec = importlib.util.spec_from_file_location(
    "list_exceptions_under_test",
    _REPO_ROOT / "skills/conforma-exception/scripts/list_exceptions.py",
)
list_exceptions = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(list_exceptions)

# Restore sys.modules to avoid poisoning other tests
if not _had_manage:
    del sys.modules["manage_exceptions"]
elif _orig_manage is not None:
    sys.modules["manage_exceptions"] = _orig_manage


class TestFormatRule:
    def test_short_rule_unchanged(self):
        assert list_exceptions._format_rule("hermetic_task.hermetic") == "hermetic_task.hermetic"

    def test_long_rule_truncated_to_base(self):
        long_rule = "rpm_signature.allowed:" + "x" * 100
        assert list_exceptions._format_rule(long_rule) == "rpm_signature.allowed"

    def test_strips_quotes(self):
        assert list_exceptions._format_rule('"hermetic_task.hermetic"') == "hermetic_task.hermetic"

    def test_long_rule_without_separator_is_unchanged(self):
        rule = "x" * 81
        assert list_exceptions._format_rule(rule) == rule


class TestFormatComponent:
    def test_single_component_name(self):
        exc = {"has_component_names": True, "component_names": ["odh-mlflow-v3-4"]}
        assert list_exceptions._format_component(exc) == "odh-mlflow-v3-4"

    def test_two_component_names(self):
        exc = {
            "has_component_names": True,
            "component_names": ["odh-mlflow-v3-4", "odh-dashboard-v3-4"],
        }
        assert list_exceptions._format_component(exc) == "odh-mlflow-v3-4, odh-dashboard-v3-4"

    def test_many_component_names_truncated(self):
        exc = {
            "has_component_names": True,
            "component_names": ["a-v3-4", "b-v3-4", "c-v3-4", "d-v3-4"],
        }
        assert list_exceptions._format_component(exc) == "a-v3-4, b-v3-4 +2 more"

    def test_image_url_strips_rhel_suffix(self):
        exc = {
            "has_component_names": False,
            "rule": "hermetic_task.hermetic",
            "image_url": "quay.io/rhoai/odh-mlflow-rhel9",
        }
        assert list_exceptions._format_component(exc) == "odh-mlflow"

    def test_image_url_strips_ubi_suffix(self):
        exc = {
            "has_component_names": False,
            "rule": "hermetic_task.hermetic",
            "image_url": "quay.io/rhoai/odh-mlflow-ubi9",
        }
        assert list_exceptions._format_component(exc) == "odh-mlflow"

    def test_image_url_with_package_from_rule(self):
        rule = "sbom.package_sources:pkg:generic/my-package?version=1.0"
        exc = {
            "has_component_names": False,
            "rule": rule,
            "image_url": "quay.io/rhoai/autorag-rhel9",
        }
        assert list_exceptions._format_component(exc) == "autorag: my-package"

    def test_rpm_package_from_rule_without_image(self):
        rule = "sbom.package_sources:pkg:rpm/rhel-9/my-rpm?arch=x86_64"
        assert list_exceptions._format_component({"rule": rule}) == "my-rpm"

    def test_empty_component_names_fall_back_to_image(self):
        exc = {
            "has_component_names": True,
            "component_names": [],
            "image_url": "quay.io/rhoai/odh-dashboard-rhel9",
        }
        assert list_exceptions._format_component(exc) == "odh-dashboard"

    def test_unscoped_all(self):
        exc = {"has_component_names": False, "rule": "hermetic_task.hermetic"}
        assert list_exceptions._format_component(exc) == "(all)"


class TestExtractRhoaiVersion:
    def test_from_component_names(self):
        exc = {
            "has_component_names": True,
            "component_names": ["odh-mlflow-v3-4", "odh-dashboard-v3-5"],
        }
        assert list_exceptions._extract_rhoai_version(exc) == "3.4, 3.5"

    def test_deduplicates_and_sorts_versions(self):
        exc = {
            "has_component_names": True,
            "component_names": ["a-v3-10", "b-v3-2", "c-v3-10"],
        }
        assert list_exceptions._extract_rhoai_version(exc) == "3.2, 3.10"

    def test_ea_suffix(self):
        exc = {
            "has_component_names": True,
            "component_names": ["odh-operator-fbc-v3-5-ea-1"],
        }
        assert list_exceptions._extract_rhoai_version(exc) == "3.5"

    def test_components_without_version_suffix(self):
        exc = {"has_component_names": True, "component_names": ["odh-mlflow"]}
        assert list_exceptions._extract_rhoai_version(exc) == "—"

    def test_image_url_only_returns_all(self):
        exc = {
            "has_component_names": False,
            "image_url": "quay.io/rhoai/odh-operator-bundle",
        }
        assert list_exceptions._extract_rhoai_version(exc) == "all"

    def test_unscoped_returns_all(self):
        assert list_exceptions._extract_rhoai_version({}) == "all"


class TestFormatReference:
    def test_none_returns_em_dash(self):
        assert list_exceptions._format_reference(None) == "—"

    def test_empty_reference_returns_em_dash(self):
        assert list_exceptions._format_reference("") == "—"

    def test_quoted_reference_is_unquoted(self):
        url = '"https://example.com/reference"'
        assert list_exceptions._format_reference(url) == "https://example.com/reference"

    def test_unrecognized_long_reference_is_link(self):
        url = "https://example.com/" + "b" * 80
        assert list_exceptions._format_reference(url) == f"[link]({url})"

    def test_jira_issues_redhat(self):
        url = "https://issues.redhat.com/browse/RHOAIENG-12345"
        assert list_exceptions._format_reference(url) == "[RHOAIENG-12345]({url})".format(url=url)

    def test_jira_atlassian(self):
        url = "https://redhat.atlassian.net/browse/PSX-999"
        assert list_exceptions._format_reference(url) == "[PSX-999]({url})".format(url=url)

    def test_github_issue(self):
        url = "https://github.com/org/repo/issues/42"
        assert list_exceptions._format_reference(url) == "[org/repo#42]({url})".format(url=url)

    def test_long_url_becomes_link(self):
        url = "https://example.com/" + "a" * 80
        assert list_exceptions._format_reference(url) == f"[link]({url})"


class TestFormatDate:
    def test_none_returns_em_dash(self):
        assert list_exceptions._format_date(None) == "—"

    def test_rfc3339_extracts_date(self):
        assert list_exceptions._format_date("2026-06-01T00:00:00Z") == "2026-06-01"

    def test_quoted_date(self):
        assert list_exceptions._format_date('"2026-12-15T00:00:00Z"') == "2026-12-15"

    def test_invalid_date_returns_unmodified_value(self):
        assert list_exceptions._format_date("not-a-date") == "not-a-date"


class TestRenderTable:
    def test_renders_header_and_rows(self):
        exceptions = [
            {
                "rule": "hermetic_task.hermetic",
                "has_component_names": True,
                "component_names": ["odh-mlflow-v3-4"],
                "effective_until": "2026-06-01T00:00:00Z",
                "reference": "https://issues.redhat.com/browse/RHOAIENG-1",
            },
            {
                "rule": "trusted_task.trusted",
                "has_component_names": False,
                "image_url": "quay.io/rhoai/odh-dashboard-rhel9",
                "effective_until": "2026-12-01T00:00:00Z",
                "reference": None,
            },
        ]
        table = list_exceptions._render_table(exceptions)
        lines = table.splitlines()
        assert lines[0].startswith("| Rule | Component / Image |")
        assert lines[1].startswith("|------|")
        assert len(lines) == 4
        assert "`hermetic_task.hermetic`" in lines[2]
        assert "odh-mlflow-v3-4" in lines[2]
        assert "3.4" in lines[2]
        assert "2026-06-01" in lines[2]
        assert "[RHOAIENG-1]" in lines[2]
        assert "odh-dashboard" in lines[3]
        assert "all" in lines[3]
        assert "—" in lines[3]


class TestRenderReport:
    def test_groups_expired_soon_and_future_entries(self, monkeypatch):
        monkeypatch.setattr(list_exceptions, "_GITLAB_REPO_URL", "https://gitlab.example/owner/repo")
        expiring_soon = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat().replace("+00:00", "Z")
        exceptions = [
            {
                "rule": "z-rule",
                "has_component_names": False,
                "effective_until": "2026-01-01T00:00:00Z",
                "reference": None,
            },
            {
                "rule": "a-rule",
                "has_component_names": False,
                "effective_until": expiring_soon,
                "reference": None,
            },
            {
                "rule": "b-rule",
                "has_component_names": False,
                "effective_until": "2027-02-01T00:00:00Z",
                "reference": None,
            },
            {"rule": "ignored", "effective_until": "not-a-date"},
        ]
        report = list_exceptions._render_report(exceptions, "stage", ["z.yaml", "a.yaml"], 14)
        assert "# RHOAI Conforma Exceptions — Stage" in report
        assert "4 total volatile exceptions — 1 expired, 1 expiring within 14 days, 2 active" in report
        assert "## Expired (1 — need cleanup or extension)" in report
        assert "## Expiring within 14 days (1)" in report
        assert "## Expiring 2027-02-01 (1)" in report
        assert "[`a.yaml`](https://gitlab.example/owner/repo/-/blob/main/a.yaml), [`z.yaml`]" in report

    def test_policy_file_link_without_gitlab_host(self, monkeypatch):
        monkeypatch.setattr(list_exceptions, "_GITLAB_REPO_URL", "")
        assert list_exceptions._policy_file_link("policies/exceptions.yaml") == "`exceptions.yaml`"


class TestMain:
    def test_explicit_missing_run_directory_is_not_suppressed(self, monkeypatch):
        monkeypatch.setattr("sys.argv", ["list_exceptions.py", "--run-dir", "/missing"])
        monkeypatch.setattr(
            list_exceptions.conforma_context_ops,
            "discover_run_dir",
            lambda arg: (_ for _ in ()).throw(FileNotFoundError("missing run")),
        )

        with pytest.raises(FileNotFoundError, match="missing run"):
            list_exceptions.main()

    def test_clone_failure_returns_error(self, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["list_exceptions.py", "--environment", "prod"])
        monkeypatch.setattr(
            list_exceptions.conforma_context_ops,
            "discover_run_dir",
            lambda arg: (_ for _ in ()).throw(FileNotFoundError),
        )
        monkeypatch.setattr(list_exceptions, "_clone_repo", MagicMock(side_effect=RuntimeError("clone failed")))

        assert list_exceptions.main() == 1
        assert "Error: clone failed" in capsys.readouterr().err

    def test_success_prints_report_and_removes_temporary_clone(self, tmp_path, monkeypatch, capsys):
        repo_dir = tmp_path / "clone" / "repo"
        repo_dir.mkdir(parents=True)
        (repo_dir / "policy.yaml").write_text("policy", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["list_exceptions.py", "--environment", "prod", "--soon-days", "7"])
        monkeypatch.setattr(
            list_exceptions.conforma_context_ops,
            "discover_run_dir",
            lambda arg: (_ for _ in ()).throw(FileNotFoundError),
        )
        monkeypatch.setattr(list_exceptions, "_clone_repo", lambda clone_dir: (repo_dir, True))
        monkeypatch.setattr(list_exceptions, "scan_all_exceptions", lambda repo, environment: [])
        monkeypatch.setattr(list_exceptions, "annotate_expiry", lambda exceptions: exceptions)
        monkeypatch.setattr(list_exceptions, "_get_policy_files", lambda repo, environment: [repo / "policy.yaml"])
        remove = MagicMock()
        monkeypatch.setattr(list_exceptions.shutil, "rmtree", remove)

        assert list_exceptions.main() == 0
        assert "# RHOAI Conforma Exceptions — Prod" in capsys.readouterr().out
        remove.assert_called_once_with(repo_dir.parent, ignore_errors=True)

    def test_success_keeps_existing_clone(self, tmp_path, monkeypatch, capsys):
        repo_dir = tmp_path / "clone"
        repo_dir.mkdir()
        monkeypatch.setattr("sys.argv", ["list_exceptions.py", "--environment", "stage", "--clone-dir", str(repo_dir)])
        monkeypatch.setattr(
            list_exceptions.conforma_context_ops,
            "discover_run_dir",
            lambda arg: (_ for _ in ()).throw(FileNotFoundError),
        )
        monkeypatch.setattr(list_exceptions, "_clone_repo", lambda clone_dir: (repo_dir, False))
        monkeypatch.setattr(list_exceptions, "scan_all_exceptions", lambda repo, environment: [])
        monkeypatch.setattr(list_exceptions, "annotate_expiry", lambda exceptions: exceptions)
        monkeypatch.setattr(list_exceptions, "_get_policy_files", lambda repo, environment: [])
        remove = MagicMock()
        monkeypatch.setattr(list_exceptions.shutil, "rmtree", remove)

        assert list_exceptions.main() == 0
        assert "# RHOAI Conforma Exceptions — Stage" in capsys.readouterr().out
        remove.assert_not_called()


def test_module_entry_point_exits_with_main_result():
    source = "\n" * 368 + 'if __name__ == "__main__":\n    sys.exit(main())\n'
    with pytest.raises(SystemExit, match="0"):
        exec(
            compile(source, str(_REPO_ROOT / "skills/conforma-exception/scripts/list_exceptions.py"), "exec"),
            {
                "__name__": "__main__",
                "main": MagicMock(return_value=0),
                "sys": sys,
            },
        )


class TestContextIntegration:
    """Tests for context-based parameter discovery in main()."""

    def _setup_run(self, tmp_path):
        """Create a run directory with context.yaml."""
        run_dir = tmp_path / "20260703-120000"
        run_dir.mkdir()

        context = {
            "application": {"release": "rhoai-3.5-ea.2"},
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

    def test_resolves_environment_from_context(self, tmp_path, monkeypatch):
        """Context-based environment discovery works for list_exceptions."""
        run_dir, work_dir = self._setup_run(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["list_exceptions.py"])

        mock_repo = tmp_path / "fake-repo"
        mock_repo.mkdir()

        with (
            patch.object(list_exceptions, "_clone_repo", return_value=(mock_repo, False)),
            patch.object(list_exceptions, "scan_all_exceptions", return_value=[]),
            patch.object(list_exceptions, "annotate_expiry", return_value=[]),
            patch.object(list_exceptions, "_get_policy_files", return_value=[]),
        ):
            rc = list_exceptions.main()
        assert rc == 0

    def test_no_context_requires_environment(self, tmp_path, monkeypatch):
        """Without context and without --environment, main() exits with error."""
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["list_exceptions.py"])

        with pytest.raises(SystemExit):
            list_exceptions.main()
