"""Tests for conforma-exception generate_report.py."""

from __future__ import annotations


import json
import runpy

import pytest
import yaml

import conforma_context_ops
import generate_report


def test_helper_labels_and_cells_cover_fallbacks(monkeypatch):
    assert generate_report._build_policy_file_url("config/policy.yaml").endswith("/config/policy.yaml")
    assert generate_report._exception_label({"comment_header_lines": ["# http://example", "# impacted: x", "# dates 2026"]}) == ""
    assert generate_report._exception_label({"comment_header_lines": ["# " + "x" * 70]}) == "x" * 57 + "..."
    assert generate_report._exception_label({"rule": "rule:detail"}) == "rule"
    assert generate_report._exception_label({"rule": "plain"}) == "plain"

    assert generate_report._reference_label({"reference": "https://redhat.atlassian.net/browse/ABC-1"}) == (
        "ABC-1",
        "https://redhat.atlassian.net/browse/ABC-1",
    )
    assert generate_report._reference_label({"reference": "https://issues.redhat.com/browse/ABC-2"})[0] == "ABC-2"
    assert generate_report._reference_label({"reference": "https://github.com/org/repo/issues/42"})[0] == "issues#42"
    assert generate_report._reference_label({"reference": "https://github.com/x"})[0] == "github.com#x"
    assert generate_report._reference_label({"reference": "github.com/"}) == ("", "github.com/")
    assert generate_report._reference_label({"reference": "a" * 40})[0] == "a" * 30
    assert generate_report._reference_label({}) == ("--", "")

    assert generate_report._policy_label("fbc-rhoai.yaml") == "fbc"
    assert generate_report._policy_label("registry-rhoai.yaml") == "registry"
    assert generate_report._policy_label("custom.yaml") == "custom"
    assert generate_report._md_link("text", "") == "text"
    assert generate_report._md_link("text", "url") == "[text](url)"
    assert generate_report._strip_version_suffix("odh-dashboard-v3-5") == "odh-dashboard"

    assert generate_report._component_cell({"component_names": ["one"]}) == "`one`"
    assert generate_report._component_cell({"component_names": ["b", "a"]}) == "`a`, `b`"
    assert generate_report._component_cell({"component_names": ["a", "b", "c", "d"]}) == "4 components"
    assert generate_report._component_cell({"image_url": "quay.io/example:latest"}) == "`quay.io/example:latest`"
    assert generate_report._component_cell({}) == "all"
    assert generate_report._components_by_release(
        {"evidence": {"still_violating_releases": ["rhoai-3.4"], "still_violating_components": ["other"]}}
    ) == {"rhoai-3.4": []}
    assert generate_report._effective_until_cell({"effective_until": "", "is_expired": False, "expires_in_days": 2}) == "-- (in 2d)"
    assert generate_report._effective_until_detail({"effective_until": "", "is_expired": False, "expires_in_days": 2}) == "**Effective until**: -- (in 2 days)"


def test_append_matrix_table_covers_release_and_action_branches(monkeypatch):
    lines = []
    generate_report._append_matrix_table(
        lines,
        [
            {
                "comment_header_lines": ["# Example"],
                "rule": "rule",
                "effective_until": "2026-01-01",
                "is_expired": False,
                "expires_in_days": 5,
                "reference": "",
                "file": "custom.yaml",
                "component_names": ["component"],
                "evidence": {"still_violating_releases": ["rhoai-3.4"], "still_violating_components": ["component-v3-4"]},
                "recommended_action": "custom-action",
                "is_unscoped": True,
            }
        ],
        ["rhoai-3.4", "rhoai-3.5"],
        False,
        report_created_at={"rhoai-3.4": "2026-01-02"},
        report_urls={"rhoai-3.4": "url"},
    )
    rendered = "\n".join(lines)
    assert "(2026-01-02)" in rendered
    assert "custom-action (unscoped, no componentNames)" in rendered
    assert "**1** comp" in rendered
    assert "--" in rendered


def test_generate_markdown_covers_missing_report_and_detail_fallbacks(monkeypatch):
    data = {
        "generated_at": "unknown",
        "releases_checked": ["rhoai-3.4"],
        "assessed_exceptions": [
            {
                "rule": "rule",
                "reference": "plain-reference",
                "file": "custom.yaml",
                "is_expired": True,
                "classification": "other",
                "recommended_action": "unknown-action",
                "evidence": {"still_violating_releases": [], "still_violating_components": []},
            }
        ],
    }
    monkeypatch.setattr(generate_report, "_build_report_url", lambda *_args: "")
    monkeypatch.setattr(generate_report, "_reference_label", lambda _exc: ("plain-reference", ""))
    md = generate_report.generate_markdown(data, "prod")
    assert "*(no report)*" in md
    assert "**Reference**: plain-reference" in md
    assert "**unknown-action**" in md

    data["assessed_exceptions"][0]["evidence"] = {
        "still_violating_releases": ["rhoai-3.4"],
        "still_violating_components": ["component-v3-5"],
        "report_urls": {"rhoai-3.4": "provided-url"},
    }
    data["releases_checked"] = ["rhoai-3.4"]
    md = generate_report.generate_markdown(data, "prod")
    assert "provided-url" in md
    assert "| rhoai-3.4 | -- |" in md

    assert "## Policy files" not in generate_report.generate_markdown(
        {"generated_at": "unknown", "releases_checked": [], "assessed_exceptions": []}, "prod"
    )


def test_main_explicit_inputs_and_action_plan(tmp_path, monkeypatch, capsys):
    assessed = tmp_path / "assessed.yaml"
    assessed.write_text(yaml.safe_dump(_minimal_expired_data()), encoding="utf-8")
    output = tmp_path / "nested" / "report.md"
    plan = tmp_path / "nested" / "plan.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "generate_report.py",
            "--assessed-input",
            str(assessed),
            "--output",
            str(output),
            "--action-plan-output",
            str(plan),
            "--environment",
            "stage",
        ],
    )
    assert generate_report.main() == 0
    assert output.is_file()
    assert json.loads(plan.read_text()) ["total_actions"] == 2
    assert "Action plan: 2 actions" in capsys.readouterr().err


def test_main_missing_explicit_run_dir_raises(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["generate_report.py", "--run-dir", str(tmp_path / "missing")])
    with pytest.raises(FileNotFoundError):
        generate_report.main()


def test_main_missing_output_and_assessment_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["generate_report.py", "--environment", "prod"])
    assert generate_report.main() == 1
    assert "--assessed-input is required" in capsys.readouterr().err

    assessed = tmp_path / "missing.yaml"
    monkeypatch.setattr("sys.argv", ["generate_report.py", "--assessed-input", str(assessed), "--environment", "prod"])
    assert generate_report.main() == 1
    assert "--output is required" in capsys.readouterr().err

    monkeypatch.setattr(
        "sys.argv",
        [
            "generate_report.py",
            "--assessed-input",
            str(assessed),
            "--output",
            str(tmp_path / "report.md"),
            "--environment",
            "prod",
        ],
    )
    assert generate_report.main() == 1
    assert "assessment file not found" in capsys.readouterr().err


def test_main_context_without_assessed_input_returns_error(monkeypatch, capsys):
    monkeypatch.setattr(generate_report.conforma_context_ops, "discover_run_dir", lambda _arg: "run")
    monkeypatch.setattr(generate_report.conforma_context_ops, "load", lambda _run: {"environment": "prod"})
    monkeypatch.setattr("sys.argv", ["generate_report.py"])
    assert generate_report.main() == 1
    assert "--assessed-input is required" in capsys.readouterr().err


def test_module_entrypoint_invokes_main(monkeypatch):
    monkeypatch.setattr("sys.argv", ["generate_report.py", "--assessed-input", "missing"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(generate_report.__file__, run_name="__main__")
    assert exc.value.code == 1


def _minimal_expired_data() -> dict:
    """Assessment data for expired-only scope."""
    return {
        "generated_at": "2026-06-01T12:00:00Z",
        "scope": "expired",
        "releases_checked": ["rhoai-3.4"],
        "releases_not_checked": [],
        "report_created_at": {"rhoai-3.4": "2026-05-28T00:00:00Z"},
        "assessed_exceptions": [
            {
                "rule": "hermetic_task.hermetic",
                "comment_header_lines": ["# Hermetic build exception"],
                "effective_until": "2026-01-01T00:00:00Z",
                "is_expired": True,
                "expired_days_ago": 151,
                "classification": "still_needed",
                "recommended_action": "extend",
                "reference": "https://issues.redhat.com/browse/RHOAIENG-12345",
                "file": "config/prod/registry-rhoai-3.4.yaml",
                "component_names": ["odh-mlflow-v3-4"],
                "is_unscoped": False,
                "evidence": {
                    "still_violating_releases": ["rhoai-3.4"],
                    "still_violating_components": ["odh-mlflow-v3-4"],
                    "resolved_in_releases": [],
                    "report_urls": {},
                },
            },
            {
                "rule": "rpm_signature.allowed:abc123",
                "effective_until": "2025-12-01T00:00:00Z",
                "is_expired": True,
                "expired_days_ago": 182,
                "classification": "no_longer_needed",
                "recommended_action": "remove",
                "reference": "",
                "file": "config/prod/fbc-rhoai-3.4.yaml",
                "component_names": [],
                "image_url": "quay.io/rhoai/odh-operator-bundle",
                "is_unscoped": True,
                "evidence": {
                    "still_violating_releases": [],
                    "still_violating_components": [],
                    "resolved_in_releases": ["rhoai-3.4"],
                    "report_urls": {},
                },
            },
        ],
    }


def _minimal_all_scope_data() -> dict:
    """Assessment data for mixed expired + active scope."""
    return {
        "generated_at": "2026-06-01T12:00:00Z",
        "scope": "all",
        "releases_checked": ["rhoai-3.4", "rhoai-3.5"],
        "releases_not_checked": [
            {"release": "rhoai-3.3", "error": "report not found"},
        ],
        "report_created_at": {
            "rhoai-3.4": "2026-05-28T00:00:00Z",
            "rhoai-3.5": "2026-05-29T00:00:00Z",
        },
        "assessed_exceptions": [
            {
                "rule": "trusted_task.trusted",
                "effective_until": "2026-12-01T00:00:00Z",
                "is_expired": False,
                "expires_in_days": 183,
                "classification": "still_needed",
                "recommended_action": "keep",
                "reference": "https://github.com/org/repo/issues/42",
                "file": "config/prod/registry-rhoai-3.5.yaml",
                "component_names": ["odh-modelmesh-v3-5"],
                "is_unscoped": False,
                "evidence": {
                    "still_violating_releases": ["rhoai-3.5"],
                    "still_violating_components": ["odh-modelmesh-v3-5"],
                    "resolved_in_releases": ["rhoai-3.4"],
                    "report_urls": {},
                },
            },
            {
                "rule": "prefetch_mode.permissive",
                "effective_until": "2026-03-01T00:00:00Z",
                "is_expired": True,
                "expired_days_ago": 92,
                "classification": "partially_needed",
                "recommended_action": "narrow_and_extend",
                "reference": "https://redhat.atlassian.net/browse/PSX-999",
                "file": "config/prod/registry-rhoai-3.4.yaml",
                "component_names": ["odh-notebooks-v3-4", "odh-dashboard-v3-4"],
                "is_unscoped": False,
                "evidence": {
                    "still_violating_releases": ["rhoai-3.4"],
                    "still_violating_components": ["odh-notebooks-v3-4"],
                    "resolved_in_releases": ["rhoai-3.5"],
                    "report_urls": {},
                },
            },
        ],
    }


class TestGenerateMarkdown:
    def test_expired_scope_header_and_summary(self):
        md = generate_report.generate_markdown(_minimal_expired_data(), environment="prod")
        assert "# RHOAI Conforma Expired Exceptions" in md
        assert "## Summary" in md
        assert "Expired | Still needed | Can remove | Need modernizing" in md
        assert "| 2 |" in md

    def test_expired_scope_includes_removable_section(self):
        md = generate_report.generate_markdown(_minimal_expired_data(), environment="prod")
        assert "## Can remove" in md
        assert "## Exception / Release Matrix" in md
        assert "## Details per exception" in md
        assert "hermetic_task.hermetic" in md
        assert "[RHOAIENG-12345]" in md
        assert "`[fbc]`" in md

    def test_all_scope_header_and_summary(self):
        md = generate_report.generate_markdown(_minimal_all_scope_data(), environment="prod")
        assert "# RHOAI Conforma Exception Assessment" in md
        assert "Total | Expired | Active | Can remove" in md
        assert "> **Not checked:** rhoai-3.3: report not found" in md
        assert "Effective Until" in md
        assert "in 183d" in md

    def test_footer_present(self):
        md = generate_report.generate_markdown(_minimal_expired_data(), environment="prod")
        assert "Generated by conforma-analyze + conforma-exception skills" in md


class TestBuildActionPlan:
    def test_skips_keep_actions(self):
        plan = generate_report.build_action_plan(_minimal_all_scope_data())
        assert plan["total_skipped_keep"] == 1
        assert plan["total_actions"] == 1
        assert len(plan["actions"]) == 1

    def test_action_fields_and_sort_order(self):
        plan = generate_report.build_action_plan(_minimal_expired_data())
        assert plan["generated_at"] == "2026-06-01T12:00:00Z"
        assert plan["total_actions"] == 2
        actions = plan["actions"]
        assert actions[0]["action"] == "remove"
        assert actions[1]["action"] == "extend"
        assert actions[0]["label"]
        assert actions[0]["policy_file"].endswith(".yaml")
        assert "rhoai-3.4" in actions[1]["versions"]

    def test_unscoped_flag_preserved(self):
        plan = generate_report.build_action_plan(_minimal_expired_data())
        remove_action = plan["actions"][0]
        assert remove_action["is_unscoped"] is True
        assert remove_action["resolved_in"] == ["rhoai-3.4"]


class TestContextIntegration:
    """Tests for context-based parameter discovery in main()."""

    def _setup_run(self, tmp_path):
        """Create a run directory with context.yaml and assessed YAML file."""
        run_dir = tmp_path / "20260703-120000"
        run_dir.mkdir()

        assessed_data = _minimal_expired_data()
        assessed_path = run_dir / "assessed.yaml"
        assessed_path.write_text(yaml.dump(assessed_data), encoding="utf-8")

        context = {
            "application": {"release": "rhoai-3.4"},
            "environment": "prod",
            "run": {"run_dir": conforma_context_ops.contract_home(run_dir)},
            "steps": {
                "assess": {
                    "status": "completed",
                    "assessed_yaml": "assessed.yaml",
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

    def test_resolves_params_from_context(self, tmp_path, monkeypatch):
        """Zero-arg invocation resolves assessed-input, output, environment from context."""
        run_dir, work_dir = self._setup_run(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["generate_report.py"])

        rc = generate_report.main()
        assert rc == 0
        assert (run_dir / "exceptions-report.md").is_file()

    def test_no_context_requires_assessed_input(self, tmp_path, monkeypatch):
        """Without context and without --assessed-input, main() exits with error."""
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["generate_report.py"])

        with pytest.raises(SystemExit):
            generate_report.main()
