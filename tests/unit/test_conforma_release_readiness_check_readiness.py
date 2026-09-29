"""Tests for conforma-release-readiness check_readiness.py."""

from __future__ import annotations

import sys
import types
import runpy
from unittest.mock import patch

import pytest
import yaml

import check_readiness
import conforma_context_ops


def test_load_violations_accepts_wrapped_and_unwrapped_yaml(tmp_path):
    wrapped = tmp_path / "wrapped.yaml"
    wrapped.write_text("violation_data:\n  violations_by_rule: {}\n", encoding="utf-8")
    plain = tmp_path / "plain.yaml"
    plain.write_text("violations_by_rule: {}\n", encoding="utf-8")

    assert check_readiness.load_violations(wrapped) == {"violations_by_rule": {}}
    assert check_readiness.load_violations(plain) == {"violations_by_rule": {}}


def test_load_exceptions_uses_scanner_and_annotation(tmp_path):
    scanner = types.ModuleType("manage_exceptions")
    raw = [{"rule": "rule", "is_expired": False}]
    scanner.scan_all_exceptions = lambda clone, environment: raw
    scanner.annotate_expiry = lambda exceptions: [
        {**exceptions[0], "annotated": True}
    ]
    with patch.dict(sys.modules, {"manage_exceptions": scanner}):
        result = check_readiness.load_exceptions(tmp_path, "prod")

    assert result == [{"rule": "rule", "is_expired": False, "annotated": True}]


def test_load_exceptions_returns_empty_when_scanner_is_unavailable(tmp_path):
    with patch.dict(sys.modules, {"manage_exceptions": None}):
        assert check_readiness.load_exceptions(tmp_path, "stage") == []


@pytest.fixture
def violations_data():
    return {
        "violations_by_rule": {
            "hermetic_task.hermetic": {
                "title": "Hermetic build required",
                "base_code": "hermetic_task.hermetic",
                "releases": {
                    "rhoai-3.4": ["comp-a", "comp-b"],
                    "rhoai-3.5": [],
                },
            },
            "trusted_task.trusted": {
                "title": "Task must be trusted",
                "base_code": "trusted_task.trusted",
                "releases": {
                    "rhoai-3.4": ["comp-c"],
                    "rhoai-3.5": ["comp-d"],
                },
            },
        },
    }


class TestCheckReadiness:
    def test_all_covered_is_ship(self, violations_data):
        exceptions = [
            {
                "rule": "hermetic_task.hermetic",
                "is_expired": False,
                "is_unscoped": True,
                "component_names": [],
                "expires_in_days": 30,
            },
            {
                "rule": "trusted_task.trusted",
                "is_expired": False,
                "is_unscoped": False,
                "component_names": ["comp-c"],
                "expires_in_days": 60,
            },
        ]
        result = check_readiness.check_readiness("rhoai-3.4", violations_data, exceptions)
        assert result["verdict"] == "SHIP"
        assert result["blocking_count"] == 0
        assert result["covered_count"] == 2

    def test_uncovered_is_no_ship(self, violations_data):
        result = check_readiness.check_readiness("rhoai-3.4", violations_data, [])
        assert result["verdict"] == "NO-SHIP"
        assert result["blocking_count"] == 2

    def test_partial_coverage(self, violations_data):
        exceptions = [
            {
                "rule": "hermetic_task.hermetic",
                "is_expired": False,
                "is_unscoped": True,
                "component_names": [],
                "expires_in_days": 30,
            },
        ]
        result = check_readiness.check_readiness("rhoai-3.4", violations_data, exceptions)
        assert result["verdict"] == "NO-SHIP"
        assert result["blocking_count"] == 1
        assert result["covered_count"] == 1

    def test_no_violations_is_no_data(self, violations_data):
        result = check_readiness.check_readiness("rhoai-9.9", violations_data, [])
        assert result["verdict"] == "NO-DATA"

    def test_expiring_soon_flagged(self, violations_data):
        exceptions = [
            {
                "rule": "hermetic_task.hermetic",
                "is_expired": False,
                "is_unscoped": True,
                "component_names": [],
                "expires_in_days": 7,
                "effective_until": "2026-06-13T00:00:00Z",
            },
        ]
        result = check_readiness.check_readiness("rhoai-3.4", violations_data, exceptions, soon_days=14)
        assert len(result["expiring_soon"]) == 1
        assert result["expiring_soon"][0]["expires_in_days"] == 7

    def test_expired_exceptions_not_used(self, violations_data):
        exceptions = [
            {
                "rule": "hermetic_task.hermetic",
                "is_expired": True,
                "is_unscoped": True,
                "component_names": [],
            },
        ]
        result = check_readiness.check_readiness("rhoai-3.4", violations_data, exceptions)
        assert result["verdict"] == "NO-SHIP"

    def test_missing_rule_fields_and_nonmatching_scope_are_blocking(self):
        data = {
            "violations_by_rule": {
                "rule:detail": {"releases": {"rhoai-3.5": ["comp-a"]}},
                "empty": {"releases": {"rhoai-3.5": []}},
            }
        }
        exceptions = [
            {
                "rule": "rule:detail",
                "is_expired": False,
                "is_unscoped": False,
                "component_names": ["other-component"],
            }
        ]

        result = check_readiness.check_readiness("rhoai-3.5", data, exceptions)

        assert result["blocking_violations"] == [
            {
                "rule": "rule:detail",
                "base_code": "rule",
                "components": ["comp-a"],
                "title": "",
            }
        ]

    def test_matching_base_code_covers_scoped_component(self):
        data = {
            "violations_by_rule": {
                "rule:detail": {
                    "releases": {"rhoai-3.5": ["comp-a"]},
                }
            }
        }
        exceptions = [
            {
                "rule": "rule",
                "is_expired": False,
                "component_names": ["comp-a"],
            }
        ]

        result = check_readiness.check_readiness("rhoai-3.5", data, exceptions)

        assert result["verdict"] == "SHIP"
        assert result["covered_violations"][0]["exception"] == "rule"

    def test_expiring_boundary_and_missing_expiry_are_handled(self, violations_data):
        exceptions = [
            {
                "rule": "hermetic_task.hermetic",
                "is_expired": False,
                "is_unscoped": True,
                "expires_in_days": 14,
            },
            {
                "rule": "trusted_task.trusted",
                "is_expired": False,
                "is_unscoped": True,
            },
        ]

        result = check_readiness.check_readiness("rhoai-3.4", violations_data, exceptions)

        assert [item["expires_in_days"] for item in result["expiring_soon"]] == [14]
        assert result["active_exceptions_count"] == 2


class TestContextIntegration:
    """Tests for context-based parameter discovery in main()."""

    def _setup_run_with_violations(self, tmp_path):
        """Create a run directory with context.yaml and a violations YAML file."""
        run_dir = tmp_path / "20260703-120000"
        run_dir.mkdir()

        violations = {
            "violation_data": {
                "violations_by_rule": {
                    "hermetic_task.hermetic": {
                        "title": "Hermetic build required",
                        "base_code": "hermetic_task.hermetic",
                        "releases": {"rhoai-3.5-ea.2": ["comp-a"]},
                    },
                },
            },
        }
        viol_path = run_dir / "violations.yaml"
        viol_path.write_text(yaml.dump(violations), encoding="utf-8")

        context = {
            "application": {"release": "rhoai-3.5-ea.2"},
            "environment": "prod",
            "run": {"run_dir": conforma_context_ops.contract_home(run_dir)},
            "steps": {
                "parse": {
                    "status": "completed",
                    "violations_yaml": "violations.yaml",
                },
            },
        }
        context_path = run_dir / "context.yaml"
        context_path.write_text(yaml.dump(context), encoding="utf-8")

        work_dir = tmp_path / ".conforma"
        work_dir.mkdir(exist_ok=True)
        active_link = work_dir / ".conforma-active"
        active_link.symlink_to(run_dir)

        return run_dir, work_dir

    @patch("check_readiness.load_exceptions", return_value=[])
    def test_reads_params_from_context(self, _mock_exc, tmp_path, monkeypatch):
        """Zero-arg invocation resolves release, violations, environment from context."""
        run_dir, work_dir = self._setup_run_with_violations(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["check_readiness.py"])

        rc = check_readiness.main()
        assert rc in (0, 1)

    @patch("check_readiness.load_exceptions", return_value=[])
    def test_cli_overrides_context(self, _mock_exc, tmp_path, monkeypatch):
        """Explicit CLI args override context values."""
        run_dir, work_dir = self._setup_run_with_violations(tmp_path)
        viol_path = run_dir / "violations.yaml"
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr(
            "sys.argv",
            [
                "check_readiness.py",
                "--release",
                "rhoai-3.4",
                "--violations-input",
                str(viol_path),
                "--environment",
                "stage",
            ],
        )

        rc = check_readiness.main()
        assert rc in (0, 1)

    @patch("check_readiness.load_exceptions", return_value=[])
    def test_explicit_run_dir(self, _mock_exc, tmp_path, monkeypatch):
        """--run-dir works without symlink."""
        run_dir, _ = self._setup_run_with_violations(tmp_path)
        monkeypatch.setattr("sys.argv", ["check_readiness.py", "--run-dir", str(run_dir)])

        rc = check_readiness.main()
        assert rc in (0, 1)

    def test_text_output_covers_blocking_and_expiring_sections(self, tmp_path, monkeypatch, capsys):
        violations = tmp_path / "violations.yaml"
        violations.write_text(
            "violations_by_rule:\n"
            "  hermetic_task.hermetic:\n"
            "    releases:\n"
            "      rhoai-3.5: [comp-a]\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "sys.argv",
            [
                "check_readiness.py",
                "--release",
                "rhoai-3.5",
                "--violations-input",
                str(violations),
                "--environment",
                "prod",
                "--clone-dir",
                str(tmp_path),
                "--format",
                "text",
            ],
        )
        with patch(
            "check_readiness.load_exceptions",
            return_value=[
                {
                    "rule": "unrelated.rule",
                    "is_expired": False,
                    "expires_in_days": 3,
                }
            ],
        ):
            rc = check_readiness.main()

        output = capsys.readouterr().out
        assert rc == 1
        assert "RELEASE READINESS: rhoai-3.5" in output
        assert "BLOCKING (1)" in output
        assert "EXPIRING SOON" in output
        assert "unrelated.rule: 3d remaining" in output

    def test_text_ship_output_omits_empty_sections(self, tmp_path, monkeypatch, capsys):
        violations = tmp_path / "violations.yaml"
        violations.write_text(
            "violations_by_rule:\n"
            "  hermetic_task.hermetic:\n"
            "    releases:\n"
            "      rhoai-3.5: [comp-a]\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "sys.argv",
            [
                "check_readiness.py",
                "--release",
                "rhoai-3.5",
                "--violations-input",
                str(violations),
                "--environment",
                "prod",
                "--clone-dir",
                str(tmp_path),
                "--format",
                "text",
            ],
        )
        with patch(
            "check_readiness.load_exceptions",
            return_value=[
                {
                    "rule": "hermetic_task.hermetic",
                    "is_expired": False,
                    "is_unscoped": True,
                }
            ],
        ):
            rc = check_readiness.main()

        output = capsys.readouterr().out
        assert rc == 0
        assert "VERDICT: SHIP" in output
        assert "BLOCKING" not in output
        assert "EXPIRING SOON" not in output

    def test_missing_context_value_for_violations_reports_error(self, tmp_path, monkeypatch, capsys):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        (run_dir / "context.yaml").write_text("application: {}\n", encoding="utf-8")
        monkeypatch.setattr(
            "sys.argv",
            [
                "check_readiness.py",
                "--run-dir",
                str(run_dir),
                "--release",
                "rhoai-3.5",
                "--environment",
                "prod",
            ],
        )

        assert check_readiness.main() == 1
        assert "--violations-input is required" in capsys.readouterr().err

    def test_missing_violations_file_reports_error(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(
            "sys.argv",
            [
                "check_readiness.py",
                "--release",
                "rhoai-3.5",
                "--violations-input",
                str(tmp_path / "missing.yaml"),
                "--environment",
                "prod",
            ],
        )

        assert check_readiness.main() == 1
        assert "violations file not found" in capsys.readouterr().err

    def test_explicit_missing_run_dir_is_propagated(self, tmp_path, monkeypatch):
        missing = tmp_path / "missing-run"
        monkeypatch.setattr("sys.argv", ["check_readiness.py", "--run-dir", str(missing)])

        with pytest.raises(FileNotFoundError):
            check_readiness.main()

    def test_script_entrypoint_exits_when_arguments_are_missing(self, monkeypatch):
        monkeypatch.setattr("sys.argv", ["check_readiness.py"])

        with pytest.raises(SystemExit):
            runpy.run_path(
                "skills/conforma-release-readiness/scripts/check_readiness.py",
                run_name="__main__",
            )

    def test_no_context_requires_explicit_args(self, tmp_path, monkeypatch):
        """Without context and without required args, main() exits with error."""
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["check_readiness.py"])

        with pytest.raises(SystemExit):
            check_readiness.main()
