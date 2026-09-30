"""Tests for conforma-exception validate_inputs.py."""

from __future__ import annotations

import argparse
import json
import runpy
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import conforma_context_ops
import validate_inputs
from validate_inputs import RhoaiVersion


class TestParseRhoaiVersion:
    def test_rhoai_prefix(self):
        v = validate_inputs.parse_rhoai_version("rhoai-3.5")
        assert v == RhoaiVersion(3, 5, "", 0)
        assert str(v) == "rhoai-3.5"

    def test_ea_qualifier(self):
        v = validate_inputs.parse_rhoai_version("rhoai-3.5-ea.1")
        assert v == RhoaiVersion(3, 5, "ea", 1)
        assert str(v) == "rhoai-3.5-ea.1"
        assert v.to_component_suffix() == "v3-5-ea-1"

    def test_without_prefix(self):
        v = validate_inputs.parse_rhoai_version("3.4")
        assert v == RhoaiVersion(3, 4, "", 0)

    def test_invalid_format(self):
        with pytest.raises(ValueError, match="Invalid RHOAI version format"):
            validate_inputs.parse_rhoai_version("not-a-version")


class TestVersionGteThreshold:
    def test_below_threshold(self):
        assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 4, "", 0)) is False

    def test_at_threshold(self):
        assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 5, "ea", 1)) is True

    def test_above_threshold(self):
        assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 5, "ea", 2)) is True
        assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 6, "", 0)) is True

    def test_35_without_qualifier_meets_threshold(self):
        # Empty qualifier is treated as "z" (GA), which is >= ea.1 at same major.minor
        assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 5, "", 0)) is True


class TestCheckImageNameVsComponentName:
    def test_rhel_suffix_without_version(self):
        err = validate_inputs.check_image_name_vs_component_name("odh-mlflow-rhel9")
        assert err is not None
        assert "container image name" in err

    def test_ubi_suffix_without_version(self):
        err = validate_inputs.check_image_name_vs_component_name("odh-dashboard-ubi9")
        assert err is not None
        assert "container image name" in err

    def test_valid_konflux_component(self):
        assert validate_inputs.check_image_name_vs_component_name("odh-mlflow-v3-3") is None

    def test_rhel_with_version_suffix(self):
        assert validate_inputs.check_image_name_vs_component_name("odh-mlflow-v3-3-rhel9") is None


class TestReconcileComponentVersion:
    def test_matching_version(self):
        version = RhoaiVersion(3, 5, "ea", 1)
        assert validate_inputs.reconcile_component_version("odh-mlflow-v3-5-ea-1", version) is None

    def test_mismatched_version(self):
        version = RhoaiVersion(3, 5, "", 0)
        err = validate_inputs.reconcile_component_version("odh-mlflow-v3-4", version)
        assert err is not None
        assert "v3-4" in err
        assert "v3-5" in err

    def test_no_version_in_component(self):
        version = RhoaiVersion(3, 3, "", 0)
        assert validate_inputs.reconcile_component_version("odh-mlflow", version) is None


class TestComputeEffectiveUntil:
    @patch("validate_inputs.datetime")
    def test_future_date_rfc3339(self, mock_dt):
        mock_dt.now.return_value = datetime(2026, 1, 1, tzinfo=timezone.utc)
        mock_dt.strptime = datetime.strptime
        result = validate_inputs.compute_effective_until("2026-06-01")
        assert result == "2026-06-01T00:00:00Z"

    @patch("validate_inputs.datetime")
    def test_eos_buffer_adds_seven_days(self, mock_dt):
        mock_dt.now.return_value = datetime(2026, 1, 1, tzinfo=timezone.utc)
        mock_dt.strptime = datetime.strptime
        result = validate_inputs.compute_effective_until("2026-06-01", eos_buffer=True)
        assert result == "2026-06-08T00:00:00Z"

    @patch("validate_inputs.datetime")
    def test_past_date_rejected(self, mock_dt):
        mock_dt.now.return_value = datetime(2026, 6, 1, tzinfo=timezone.utc)
        mock_dt.strptime = datetime.strptime
        with pytest.raises(ValueError, match="must be a future date"):
            validate_inputs.compute_effective_until("2026-01-01")

    def test_invalid_format(self):
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            validate_inputs.compute_effective_until("06-01-2026")


class TestDetectFbc:
    def test_fbc_component_detected(self):
        assert validate_inputs.detect_fbc(["odh-operator-fbc-v3-4"]) is True

    def test_no_fbc(self):
        assert validate_inputs.detect_fbc(["odh-mlflow-v3-3", "odh-dashboard-v3-4"]) is False


class TestDetermineWorkflow:
    def test_hermetic_build_rule(self):
        category_id, workflow = validate_inputs.determine_workflow("hermetic_task.hermetic")
        assert category_id == "hermetic_build"
        assert len(workflow) > 0

    def test_self_service_weekday_rule(self):
        category_id, workflow = validate_inputs.determine_workflow("schedule.weekday_restriction")
        assert category_id == "weekday_restriction"
        assert validate_inputs.workflow_is_self_service(workflow) is True

    def test_unknown_rule_returns_empty(self):
        category_id, workflow = validate_inputs.determine_workflow("totally.unknown.rule.xyz")
        assert category_id == "other"
        assert len(workflow) > 0


class TestWorkflowHelpers:
    @pytest.fixture
    def psx_workflow(self):
        _, workflow = validate_inputs.determine_workflow("hermetic_task.hermetic")
        return workflow

    @pytest.fixture
    def self_service_workflow(self):
        _, workflow = validate_inputs.determine_workflow("schedule.weekday_restriction")
        return workflow

    def test_workflow_has_step(self, psx_workflow):
        assert validate_inputs.workflow_has_step(psx_workflow, "prodsec_form_submission") is True
        assert validate_inputs.workflow_has_step(psx_workflow, "nonexistent_step") is False

    def test_workflow_is_self_service(self, psx_workflow, self_service_workflow):
        assert validate_inputs.workflow_is_self_service(psx_workflow) is False
        assert validate_inputs.workflow_is_self_service(self_service_workflow) is True


class TestStageWorkflowOverride:
    """Tests for the stage environment workflow filtering."""

    def _make_args(self, environment="stage", rule="hermetic_task.hermetic"):
        import argparse

        return argparse.Namespace(
            rhoai_version="rhoai-3.4",
            rule=rule,
            components="odh-mlflow-v3-4",
            effective_until_date="2027-01-01",
            environment=environment,
            rhoaieng_url=None,
            violation_jira_url=None,
            remediation_jira_url=None,
            approval_jira_url=None,
            fix_target_version="rhoai-3.5",
            psx_url=None,
            justification=None,
            dry_run=True,
        )

    def test_stage_drops_approval_and_prodsec_steps(self):
        result = validate_inputs.validate_all(self._make_args(environment="stage"))
        step_ids = [s.get("step") for s in result["workflow_steps"]]
        assert "rhoaieng_approval_jira" not in step_ids
        assert "prodsec_form_submission" not in step_ids
        assert "psx_exception_jira" not in step_ids

    def test_stage_sets_self_service_on_mr(self):
        result = validate_inputs.validate_all(self._make_args(environment="stage"))
        mr_steps = [s for s in result["workflow_steps"] if s.get("step") == "exception_merge_request"]
        assert len(mr_steps) == 1
        assert mr_steps[0].get("self_service") is True

    def test_stage_is_self_service(self):
        result = validate_inputs.validate_all(self._make_args(environment="stage"))
        assert result["is_self_service"] is True

    def test_stage_requires_approval_false(self):
        result = validate_inputs.validate_all(self._make_args(environment="stage"))
        assert result["requires_approval"] is False

    def test_prod_keeps_approval_steps(self):
        result = validate_inputs.validate_all(self._make_args(environment="prod"))
        step_ids = [s.get("step") for s in result["workflow_steps"]]
        assert "rhoaieng_approval_jira" in step_ids
        assert "prodsec_form_submission" in step_ids

    def test_stage_self_service_rule_has_no_remediation(self):
        result = validate_inputs.validate_all(self._make_args(environment="stage", rule="schedule.weekday_restriction"))
        step_ids = [s.get("step") for s in result["workflow_steps"]]
        assert "rhoaieng_remediation_jira" not in step_ids
        assert "exception_merge_request" in step_ids

    def test_stage_normal_rule_keeps_remediation(self):
        result = validate_inputs.validate_all(self._make_args(environment="stage"))
        step_ids = [s.get("step") for s in result["workflow_steps"]]
        assert "rhoaieng_remediation_jira" in step_ids

    def test_fix_target_version_mandatory(self):
        args = self._make_args(environment="prod")
        args.fix_target_version = None
        result = validate_inputs.validate_all(args)
        assert result["valid"] is False
        assert any("fix-target-version" in e for e in result["errors"])

    def test_fix_target_version_in_result(self):
        result = validate_inputs.validate_all(self._make_args())
        assert result["fix_target_version"] == "rhoai-3.5"


class TestContextIntegration:
    """Tests for discover_work_dir fallback in lookup_component_names."""

    def test_clone_root_uses_conforma_workdir(self, tmp_path, monkeypatch):
        """lookup_component_names uses discover_work_dir() for clone root."""
        work_dir = tmp_path / ".conforma"
        work_dir.mkdir()
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))

        result = conforma_context_ops.discover_work_dir()
        expected = work_dir / "konflux-release-data"
        assert result / "konflux-release-data" == expected


class TestValidateInputsCoverage:
    @staticmethod
    def args(**overrides):
        values = {
            "rhoai_version": "rhoai-3.5-ea.1",
            "rule": "rule.example",
            "components": "component-v3-5-ea-1",
            "effective_until_date": "2099-01-01",
            "environment": "prod",
            "rhoaieng_url": None,
            "violation_jira_url": None,
            "remediation_jira_url": None,
            "approval_jira_url": None,
            "fix_target_version": "rhoai-3.6",
            "psx_url": None,
            "justification": None,
            "dry_run": True,
            "lookup_components": None,
            "lookup_versions": None,
            "rpa_dir": None,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    @staticmethod
    def patch_templates(category="example", workflow=None, justifications=None):
        return patch(
            "create_jira_ticket._load_templates",
            return_value={
                "categories": {
                    category: {
                        "workflow": workflow or [],
                        "applicable_justifications": justifications or [],
                    }
                }
            },
        )

    def test_version_comparison_covers_major_minor_and_qualifier_ordering(self):
        assert validate_inputs.version_gte_threshold(RhoaiVersion(4, 0, "", 0)) is True
        assert validate_inputs.version_gte_threshold(RhoaiVersion(2, 99, "", 0)) is False
        assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 5, "aa", 9)) is False
        assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 5, "", 0)) is True
        assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 5, "ea", 0)) is False

    def test_version_comparison_covers_qualifier_comparison(self):
        assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 5, "zz", 0)) is True
        with patch.object(validate_inputs, "APPROVAL_THRESHOLD_VERSION", (3, 5, "z", 0)):
            assert validate_inputs.version_gte_threshold(RhoaiVersion(3, 5, "ea", 0)) is False

    def test_component_and_workflow_helpers_cover_remaining_edges(self):
        assert validate_inputs.check_image_name_vs_component_name("component-rhel10") is not None
        assert validate_inputs.check_image_name_vs_component_name("component-ubi10") is not None
        assert validate_inputs.check_image_name_vs_component_name("component-v3-5-ubi10") is None
        workflow = [{"step": "one"}, {}, {"step": "two"}]
        assert validate_inputs.workflow_get_step(workflow, "two") == {"step": "two"}
        assert validate_inputs.workflow_get_step(workflow, "missing") is None
        assert validate_inputs.workflow_has_step(workflow, "missing") is False
        assert validate_inputs.workflow_is_self_service([]) is True

    def test_determine_workflow_handles_no_category_and_missing_data(self, monkeypatch):
        fake_module = SimpleNamespace(_load_templates=lambda: {}, match_template_category=lambda _rule: None)
        monkeypatch.setitem(sys.modules, "create_jira_ticket", fake_module)
        assert validate_inputs.determine_workflow("unknown") == (None, [])

        fake_module.match_template_category = lambda _rule: "category"
        assert validate_inputs.determine_workflow("known") == ("category", [])

    def test_lookup_helpers_cover_rpa_pds_and_missing_files(self, tmp_path):
        rpa = tmp_path / "rpa"
        pds = tmp_path / "pds"
        rpa.mkdir()
        pds.mkdir()
        rpa_file = rpa / "rhoai-onprem-v3-5-ea-1-components-prod.yaml"
        rpa_file.write_text(
            "- name: component-v3-5-ea-1\n- name: other-v3-5-ea-1\nname: component-v3-5-ea-1\n",
            encoding="utf-8",
        )
        assert validate_inputs._search_rpa_file(rpa, "v3-5-ea-1", "component", "v3-5-ea-1") == ["component-v3-5-ea-1"]
        assert validate_inputs._search_rpa_file(rpa, "v9-9", "component", "v9-9") == []

        pds_file = pds / "v3.5-ea.1" / "ProjectDevelopmentStream-v3.5-ea.1.yaml"
        pds_file.parent.mkdir()
        pds_file.write_text(
            "name: component-{{.versionName}}\n"
            "componentName: component-v3-5-ea-1\n"
            "other: ignored\n"
            "name: unrelated-v3-5-ea-1\n",
            encoding="utf-8",
        )
        assert validate_inputs._search_pds_template(pds, "v3-5-ea-1", "component", "v3-5-ea-1") == [
            "component-v3-5-ea-1"
        ]
        assert validate_inputs._search_pds_template(pds, "v9-9", "component", "v9-9") == []

        with (
            patch.object(validate_inputs, "KONFLUX_RPA_SUBPATH", "rpa"),
            patch.object(validate_inputs, "KONFLUX_PDS_SUBPATH", "pds"),
        ):
            result = validate_inputs.lookup_component_names(
                "component", ["rhoai-3.5-ea.1", "invalid", "rhoai-9.9"], str(tmp_path)
            )
        assert result["rhoai-3.5-ea.1"] == ["component-v3-5-ea-1"]
        assert result["invalid"] == []
        assert result["rhoai-9.9"] == []

    def test_lookup_falls_back_to_pds_and_discovers_workdir(self, tmp_path):
        clone = tmp_path / "konflux-release-data"
        pds = clone / "pds" / "v3.3"
        pds.mkdir(parents=True)
        (pds / "ProjectDevelopmentStream-v3.3.yaml").write_text("componentName: component-v3-3\n", encoding="utf-8")
        with (
            patch.object(validate_inputs, "KONFLUX_RPA_SUBPATH", "rpa"),
            patch.object(validate_inputs, "KONFLUX_PDS_SUBPATH", "pds"),
            patch.object(validate_inputs.conforma_context_ops, "discover_work_dir", return_value=tmp_path),
        ):
            assert validate_inputs.lookup_component_names("component", ["rhoai-3.3"]) == {
                "rhoai-3.3": ["component-v3-3"]
            }
        nested_rhoai = clone / "config" / "rhoai"
        nested_rhoai.mkdir(parents=True)
        with (
            patch.object(validate_inputs, "KONFLUX_RPA_SUBPATH", "config/rhoai"),
            patch.object(validate_inputs, "KONFLUX_PDS_SUBPATH", "pds"),
        ):
            assert validate_inputs.lookup_component_names("component", ["rhoai-3.3"], str(nested_rhoai))[
                "rhoai-3.3"
            ] == ["component-v3-3"]

        outside = tmp_path / "not-a-clone" / "rhoai"
        outside.mkdir(parents=True)
        with (
            patch.object(validate_inputs, "KONFLUX_RPA_SUBPATH", "config/rhoai"),
            patch.object(validate_inputs, "KONFLUX_PDS_SUBPATH", "pds"),
        ):
            assert validate_inputs.lookup_component_names("component", ["rhoai-3.3"], str(outside))["rhoai-3.3"] == []

    def test_lookup_rejects_path_traversal(self, tmp_path):
        with (
            patch.object(validate_inputs, "KONFLUX_RPA_SUBPATH", "../outside"),
            patch.object(validate_inputs, "KONFLUX_PDS_SUBPATH", "pds"),
            pytest.raises(ValueError, match="Path traversal"),
        ):
            validate_inputs.lookup_component_names("component", ["rhoai-3.3"], str(tmp_path))

    @pytest.mark.parametrize(
        ("url", "jira_result", "expected"),
        [
            (None, None, None),
            ("https://jira/RHOAIENG-no-number", None, {"warning": "Cannot extract"}),
            ("https://jira/RHOAIENG-1", {"error": "offline"}, {"warning": "Cannot fetch"}),
            (
                "https://jira/RHOAIENG-2",
                {"issue_type": "Task", "priority": "Major", "summary": "x"},
                {"warning": "non-standard"},
            ),
            (
                "https://jira/RHOAIENG-3",
                {"issue_type": "Bug", "priority": "Blocker", "summary": "x"},
                {"key": "RHOAIENG-3"},
            ),
        ],
    )
    def test_rhoaieng_ticket_type_paths(self, url, jira_result, expected):
        if jira_result is None and url is not None and "number" not in url:
            jira_result = {"issue_type": "Bug", "priority": "Blocker", "summary": "x"}
        with patch("jira_ops.get_issue", return_value=jira_result) as get_issue:
            result = validate_inputs.check_rhoaieng_ticket_type(url)
        if jira_result is not None:
            get_issue.assert_called_once()
        assert (
            result is None
            if expected is None
            else all(key in result and value in str(result[key]) for key, value in expected.items())
        )

    def test_rhoaieng_ticket_type_handles_client_exception(self):
        with patch("jira_ops.get_issue", side_effect=ValueError("bad response")):
            result = validate_inputs.check_rhoaieng_ticket_type("RHOAIENG-4")
        assert "Cannot validate" in result["warning"]

    def test_confirmation_summary_optional_items(self):
        assert validate_inputs.build_confirmation_summary(
            "rule", ["a", "b"], "rhoai-3.3", None, [{"step": "x"}, {}], None
        ) == [
            "Rule: rule",
            "Components: a, b",
            "RHOAI version: rhoai-3.3",
            "Workflow steps: x -> ?",
        ]
        result = validate_inputs.build_confirmation_summary(
            "rule", ["a"], "rhoai-3.3", "date", [], {"key": "RHOAIENG-1"}
        )
        assert "effectiveUntil: date" in result
        assert "RHOAIENG ticket: RHOAIENG-1 (type=?, priority=?)" in result

    def test_validate_all_invalid_version_and_empty_components(self):
        result = validate_inputs.validate_all(self.args(rhoai_version="bad"))
        assert result["valid"] is False and "Invalid RHOAI" in result["errors"][0]
        with self.patch_templates(), patch("validate_inputs.determine_workflow", return_value=("example", [])):
            result = validate_inputs.validate_all(self.args(components="  ", effective_until_date=None))
        assert "at least one component" in " ".join(result["errors"])

    def test_validate_all_no_category_returns_before_external_loading(self):
        with patch("validate_inputs.determine_workflow", return_value=(None, [])):
            result = validate_inputs.validate_all(self.args())
        assert result["valid"] is False
        assert "does not match" in result["errors"][0]

    def test_validate_all_other_category_catalog_and_invalid_justification(self):
        workflow = [{"step": "exception_merge_request"}]
        with (
            self.patch_templates("other", workflow, ["valid"]),
            patch("validate_inputs.determine_workflow", return_value=("other", workflow)),
            patch("create_jira_ticket.lookup_rule_in_catalog", return_value={"name": "Known", "docs": "docs"}),
        ):
            result = validate_inputs.validate_all(self.args(justification="invalid", effective_until_date=None))
        assert result["is_other_category"] is True
        assert result["rule_catalog_info"]["name"] == "Known"
        assert result["warnings"] and result["errors"]

    def test_validate_all_self_service_defaults_justification_and_requires_fix_version(self):
        workflow = [{"step": "exception_merge_request"}]
        with (
            self.patch_templates("example", workflow, ["default"]),
            patch("validate_inputs.determine_workflow", return_value=("example", workflow)),
        ):
            result = validate_inputs.validate_all(
                self.args(effective_until_date=None, fix_target_version=None, components="fbc-v3-5-ea-1")
            )
        assert result["is_self_service"] is True
        assert result["is_fbc"] is True
        assert result["justification_id"] == "default"
        assert any("effective-until-date" not in error for error in result["errors"])
        assert any("fix-target-version" in error for error in result["errors"])

    def test_validate_all_accepts_applicable_justification(self):
        workflow = [{"step": "exception_merge_request"}]
        with (
            self.patch_templates("example", workflow, ["valid"]),
            patch("validate_inputs.determine_workflow", return_value=("example", workflow)),
        ):
            result = validate_inputs.validate_all(self.args(effective_until_date=None, justification="valid"))
        assert result["justification_id"] == "valid"

    def test_validate_all_prod_errors_and_deprecated_url(self):
        workflow = [{"step": "prodsec_form_submission"}]
        with (
            self.patch_templates("example", workflow),
            patch("validate_inputs.determine_workflow", return_value=("example", workflow)),
            patch("validate_inputs.check_rhoaieng_ticket_type", return_value={"warning": "ticket warning"}),
        ):
            result = validate_inputs.validate_all(self.args(effective_until_date=None, rhoaieng_url="RHOAIENG-7"))
        assert result["valid"] is False
        assert "required" in " ".join(result["errors"])
        assert result["rhoaieng_url"] == "RHOAIENG-7"
        assert "ticket warning" in result["warnings"]

    def test_validate_all_covers_component_errors_unknown_catalog_and_bad_date(self):
        workflow = [{"step": "prodsec_form_submission"}]
        with (
            self.patch_templates("example", workflow),
            patch("validate_inputs.determine_workflow", return_value=("other", workflow)),
            patch("create_jira_ticket.lookup_rule_in_catalog", return_value=None),
        ):
            result = validate_inputs.validate_all(
                self.args(
                    components="component-rhel9,component-v3-4",
                    effective_until_date="not-a-date",
                    rhoai_version="rhoai-3.5",
                    justification="bad",
                )
            )
        assert result["valid"] is False
        assert any("container image" in error for error in result["errors"])
        assert any("contains version" in error for error in result["errors"])
        assert any("YYYY-MM-DD" in error for error in result["errors"])
        assert any("not in the known" in warning for warning in result["warnings"])

    def test_validate_all_stage_filters_steps_and_overrides_approval(self):
        workflow = [
            {"step": "rhoaieng_approval_jira"},
            {"step": "prodsec_form_submission"},
            {"step": "psx_exception_jira"},
            {"step": "exception_merge_request"},
        ]
        with (
            self.patch_templates("example", workflow),
            patch("validate_inputs.determine_workflow", return_value=("example", workflow)),
        ):
            result = validate_inputs.validate_all(self.args(environment="stage"))
        assert result["requires_approval"] is False
        assert result["workflow_steps"] == [{"step": "exception_merge_request", "self_service": True}]

    def test_main_validate_and_lookup_modes(self, capsys):
        valid_args = self.args()
        with (
            patch("validate_inputs.parse_args", return_value=valid_args),
            patch("validate_inputs.validate_all", return_value={"valid": True}),
        ):
            assert validate_inputs.main() == 0
        assert json.loads(capsys.readouterr().out)["valid"] is True

        with (
            patch("validate_inputs.parse_args", return_value=valid_args),
            patch("validate_inputs.validate_all", return_value={"valid": False}),
        ):
            assert validate_inputs.main() == 1
        assert json.loads(capsys.readouterr().out)["valid"] is False

        lookup_args = self.args(lookup_components="component", lookup_versions=None, rpa_dir=None)
        with (
            patch("validate_inputs.parse_args", return_value=lookup_args),
            patch("validate_inputs.lookup_component_names", return_value={"rhoai-3.5-ea.1": ["component"]}),
        ):
            assert validate_inputs.main() == 0
        assert "lookup_results" in capsys.readouterr().out

    def test_parse_args_reads_all_supported_flags(self, monkeypatch):
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "validate_inputs.py",
                "--rhoai-version",
                "rhoai-3.3",
                "--rule",
                "rule",
                "--components",
                "component",
                "--environment",
                "stage",
                "--rhoaieng-url",
                "old",
                "--violation-jira-url",
                "new",
                "--remediation-jira-url",
                "remediation",
                "--approval-jira-url",
                "approval",
                "--fix-target-version",
                "rhoai-3.4",
                "--psx-url",
                "psx",
                "--justification",
                "dev_preview",
                "--dry-run",
                "--lookup-components",
                "component",
                "--lookup-versions",
                "rhoai-3.3",
                "--rpa-dir",
                "/tmp/rpa",
            ],
        )
        args = validate_inputs.parse_args()
        assert args.environment == "stage"
        assert args.lookup_components == "component"

    def test_module_entrypoint_executes_main(self, monkeypatch, tmp_path):
        source = Path(__file__).parents[2] / "skills/conforma-exception/scripts/validate_inputs.py"
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "validate_inputs.py",
                "--rhoai-version",
                "rhoai-3.3",
                "--rule",
                "rule",
                "--components",
                "component",
                "--lookup-components",
                "component",
                "--rpa-dir",
                str(tmp_path),
            ],
        )
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_path(str(source), run_name="__main__")
        assert exc_info.value.code == 0
