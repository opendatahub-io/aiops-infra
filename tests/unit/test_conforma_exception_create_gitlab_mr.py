"""Tests for conforma-exception create_gitlab_mr.py."""

from __future__ import annotations

import subprocess
import runpy
from unittest.mock import patch

import pytest

import create_gitlab_mr as mod
from exception_mr_text import build_mr_title_consolidated
from exception_mr_text import build_mr_body_consolidated
from exception_mr_text import build_mr_title
from exception_mr_text import build_mr_body
from exception_policy_file_ops import find_existing_exceptions
from exception_policy_file_ops import AmbiguousPolicyFileError

mod.PROVENANCE_SKILL = "test-skill"
mod.PROVENANCE_REPO = "test/repo"

TEST_CONFORMA_POLICY_DIR = "config/test-cluster.example.p1/product/EnterpriseContractPolicy"

RHOAI_CONFORMA_FILES = [
    "fbc-rhoai-prod.yaml",
    "fbc-rhoai-stage.yaml",
    "registry-rhoai-prod.yaml",
    "registry-rhoai-stage.yaml",
]

MULTI_PRODUCT_CONFORMA_FILES = [
    "fbc-rhoai-prod.yaml",
    "fbc-rhoai-stage.yaml",
    "registry-ai-containers-preview-prod.yaml",
    "registry-ai-containers-prod.yaml",
    "registry-rhoai-chart-prod.yaml",
    "registry-rhoai-prod.yaml",
    "registry-rhoai-stage.yaml",
]

RHOAI_SELF_SERVICE_FILES = [
    "fbc-rhoai-prod.yaml",
    "fbc-rhoai-stage.yaml",
    "registry-rhoai-prod.yaml",
    "registry-rhoai-stage.yaml",
]


@pytest.fixture(autouse=True)
def _patch_conforma_policy_dir(monkeypatch):
    monkeypatch.setattr(mod, "_CONFORMA_POLICY_DIR", TEST_CONFORMA_POLICY_DIR)
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", TEST_CONFORMA_POLICY_DIR)
    monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "rhoai")
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", ",".join(RHOAI_CONFORMA_FILES))
    monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", ",".join(RHOAI_SELF_SERVICE_FILES))


SAMPLE_POLICY_CONTENT = """\
apiVersion: enterprisecontract.io/v1alpha1
kind: EnterpriseContractPolicy
spec:
  configuration:
    volatileCriteria:
          # https://issues.redhat.com/browse/RHOAIENG-100
          # impacted versions: rhoai-3.4
          - value: hermetic_task.hermetic
            componentNames:
              - odh-dashboard-v3-4
              - odh-model-v3-4
            effectiveUntil: "2026-12-01T00:00:00Z"
            reference: https://issues.redhat.com/browse/PSX-1
          # impacted versions: rhoai-3.3
          - value: rpm_signature.allowed:abc123
            effectiveUntil: "2025-06-01T00:00:00Z"
            reference: https://issues.redhat.com/browse/PSX-2
"""


class TestDetectComponentType:
    def test_fbc_in_component_name(self):
        assert mod.detect_component_type(["odh-fbc-v3-4"]) == "fbc"

    def test_fbc_case_insensitive(self):
        assert mod.detect_component_type(["my-FBC-component-v3-4"]) == "fbc"

    def test_registry_when_no_fbc(self):
        assert mod.detect_component_type(["odh-dashboard-v3-4", "odh-model-v3-4"]) == "registry"

    def test_empty_list_defaults_registry(self):
        assert mod.detect_component_type([]) == "registry"


class TestGetTargetFile:
    def test_registry_prod_policy_path(self):
        path = mod.get_target_file("registry", "prod", is_self_service=False)
        assert path.endswith("registry-rhoai-prod.yaml")
        assert "EnterpriseContractPolicy" in path

    def test_fbc_stage_policy_path(self):
        path = mod.get_target_file("fbc", "stage", is_self_service=False)
        assert path.endswith("fbc-rhoai-stage.yaml")

    def test_self_service_registry_prod(self):
        path = mod.get_target_file("registry", "prod", is_self_service=True)
        assert path == "exceptions/registry-rhoai-prod.yaml"

    def test_self_service_fbc_stage(self):
        path = mod.get_target_file("fbc", "stage", is_self_service=True)
        assert path == "exceptions/fbc-rhoai-stage.yaml"

    def test_unknown_type_falls_back_to_glob(self, monkeypatch):
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_FILES", raising=False)
        policy = mod.get_target_file("unknown", "unknown", is_self_service=False)
        assert "unknown-*-unknown.yaml" in policy


class TestApplicationSlugFiltering:
    """Application slug must disambiguate when multiple apps share the EC dir."""

    def test_app_slug_selects_rhoai(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", ",".join(MULTI_PRODUCT_CONFORMA_FILES))
        monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "rhoai")
        path = mod.get_target_file("registry", "prod", is_self_service=False)
        assert path.endswith("registry-rhoai-prod.yaml")

    def test_app_slug_selects_ai_containers_preview(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", ",".join(MULTI_PRODUCT_CONFORMA_FILES))
        monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "ai-containers-preview")
        path = mod.get_target_file("registry", "prod", is_self_service=False)
        assert path.endswith("registry-ai-containers-preview-prod.yaml")

    def test_ambiguous_raises_without_app_slug(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", ",".join(MULTI_PRODUCT_CONFORMA_FILES))
        monkeypatch.delenv("KONFLUX_APPLICATION_SLUG", raising=False)
        with pytest.raises(AmbiguousPolicyFileError) as exc_info:
            mod.get_target_file("registry", "prod", is_self_service=False)
        assert "registry-ai-containers-preview-prod.yaml" in exc_info.value.candidates
        assert "registry-rhoai-prod.yaml" in exc_info.value.candidates

    def test_single_match_works_without_app_slug(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", ",".join(RHOAI_CONFORMA_FILES))
        monkeypatch.delenv("KONFLUX_APPLICATION_SLUG", raising=False)
        path = mod.get_target_file("registry", "prod", is_self_service=False)
        assert path.endswith("registry-rhoai-prod.yaml")

    def test_fbc_unambiguous_with_app_slug(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", ",".join(MULTI_PRODUCT_CONFORMA_FILES))
        monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "rhoai")
        path = mod.get_target_file("fbc", "prod", is_self_service=False)
        assert path.endswith("fbc-rhoai-prod.yaml")


class TestGenerateExceptionYaml:
    def test_self_service_with_components(self):
        block = mod.generate_exception_yaml(
            rule="hermetic_task.hermetic",
            components=["odh-dashboard-v3-4"],
            effective_until="2026-12-01T00:00:00Z",
            reference_url="https://issues.redhat.com/browse/PSX-1",
            rhoaieng_url=None,
            rhoai_version="rhoai-3.4",
            is_self_service=True,
        )
        assert block == (
            "- value: hermetic_task.hermetic\n"
            "  componentNames:\n"
            "    - odh-dashboard-v3-4\n"
            '  effectiveUntil: "2026-12-01T00:00:00Z"\n'
        )

    def test_self_service_weekday_restriction(self):
        block = mod.generate_exception_yaml(
            rule="schedule.weekday_restriction",
            components=[],
            effective_until="",
            reference_url="",
            rhoaieng_url=None,
            rhoai_version="rhoai-3.4",
            is_self_service=True,
            is_weekday_restriction=True,
            image_ref="sha256:abc123",
        )
        assert block == "- value: schedule.weekday_restriction\n  imageRef: sha256:abc123\n"

    def test_policy_file_block_with_comments(self):
        block = mod.generate_exception_yaml(
            rule="hermetic_task.hermetic",
            components=["odh-dashboard-v3-4"],
            effective_until="2026-12-01T00:00:00Z",
            reference_url="https://issues.redhat.com/browse/PSX-1",
            rhoaieng_url="https://issues.redhat.com/browse/RHOAIENG-1",
            rhoai_version="rhoai-3.4",
            is_self_service=False,
            reference_title="PSX ticket",
            spreadsheet_url="https://docs.google.com/spreadsheets/d/abc",
        )
        assert "          # https://issues.redhat.com/browse/RHOAIENG-1" in block
        assert "          # impacted versions: rhoai-3.4" in block
        assert "          # spreadsheet: https://docs.google.com/spreadsheets/d/abc" in block
        assert "          - value: hermetic_task.hermetic" in block
        assert "          reference: https://issues.redhat.com/browse/PSX-1  # PSX ticket" in block


class TestFindExistingExceptions:
    def test_finds_component_scoped_block(self):
        blocks = find_existing_exceptions(SAMPLE_POLICY_CONTENT, "hermetic_task.hermetic")
        assert len(blocks) == 1
        block = blocks[0]
        assert block["has_component_names"] is True
        assert block["component_names"] == ["odh-dashboard-v3-4", "odh-model-v3-4"]
        assert block["effective_until_value"] == "2026-12-01T00:00:00Z"

    def test_finds_old_style_unscoped_block(self):
        blocks = find_existing_exceptions(SAMPLE_POLICY_CONTENT, "rpm_signature.allowed:abc123")
        assert len(blocks) == 1
        block = blocks[0]
        assert block["has_component_names"] is False
        assert block["component_names"] == []
        assert block["effective_until_value"] == "2025-06-01T00:00:00Z"

    def test_base_rule_finds_suffixed_exception_block(self):
        blocks = find_existing_exceptions(SAMPLE_POLICY_CONTENT, "rpm_signature.allowed")
        assert len(blocks) == 1
        assert blocks[0]["effective_until_value"] == "2025-06-01T00:00:00Z"

    def test_base_rule_does_not_match_similar_rule_name(self):
        content = SAMPLE_POLICY_CONTENT.replace(
            "rpm_signature.allowed:abc123",
            "rpm_signature.allowed-extra:abc123",
        )
        assert find_existing_exceptions(content, "rpm_signature.allowed") == []

    def test_returns_empty_for_unknown_rule(self):
        assert find_existing_exceptions(SAMPLE_POLICY_CONTENT, "unknown.rule") == []


class TestApplyExceptionToPolicyFile:
    def test_appends_when_no_existing_exception(self, tmp_path):
        policy_file = tmp_path / "policy.yaml"
        policy_file.write_text("header:\n  volatileCriteria:\n", encoding="utf-8")
        yaml_block = mod.generate_exception_yaml(
            rule="trusted_task.trusted",
            components=["odh-model-v3-4"],
            effective_until="2027-01-01T00:00:00Z",
            reference_url="https://issues.redhat.com/browse/PSX-9",
            rhoaieng_url=None,
            rhoai_version="rhoai-3.4",
            is_self_service=False,
        )

        result = mod.apply_exception_to_policy_file(
            file_path=policy_file,
            yaml_block=yaml_block,
            is_self_service=False,
            rule="trusted_task.trusted",
            components=["odh-model-v3-4"],
            effective_until="2027-01-01T00:00:00Z",
        )

        assert result["action"] == "appended"
        content = policy_file.read_text(encoding="utf-8")
        assert "trusted_task.trusted" in content
        assert "odh-model-v3-4" in content

    def test_extends_matching_component_names(self, tmp_path):
        policy_file = tmp_path / "policy.yaml"
        policy_file.write_text(SAMPLE_POLICY_CONTENT, encoding="utf-8")
        yaml_block = mod.generate_exception_yaml(
            rule="hermetic_task.hermetic",
            components=["odh-dashboard-v3-4", "odh-model-v3-4"],
            effective_until="2027-06-01T00:00:00Z",
            reference_url="https://issues.redhat.com/browse/PSX-1",
            rhoaieng_url="https://issues.redhat.com/browse/RHOAIENG-100",
            rhoai_version="rhoai-3.4",
            is_self_service=False,
        )

        result = mod.apply_exception_to_policy_file(
            file_path=policy_file,
            yaml_block=yaml_block,
            is_self_service=False,
            rule="hermetic_task.hermetic",
            components=["odh-dashboard-v3-4", "odh-model-v3-4"],
            effective_until="2027-06-01T00:00:00Z",
        )

        assert result["action"] == "extended"
        content = policy_file.read_text(encoding="utf-8")
        assert 'effectiveUntil: "2027-06-01T00:00:00Z"' in content
        assert 'effectiveUntil: "2026-12-01T00:00:00Z"' not in content

    def test_appends_new_style_when_old_style_exists(self, tmp_path):
        policy_file = tmp_path / "policy.yaml"
        policy_file.write_text(SAMPLE_POLICY_CONTENT, encoding="utf-8")
        yaml_block = mod.generate_exception_yaml(
            rule="rpm_signature.allowed:abc123",
            components=["odh-operator-v3-3"],
            effective_until="2027-01-01T00:00:00Z",
            reference_url="https://issues.redhat.com/browse/PSX-3",
            rhoaieng_url=None,
            rhoai_version="rhoai-3.3",
            is_self_service=False,
        )

        result = mod.apply_exception_to_policy_file(
            file_path=policy_file,
            yaml_block=yaml_block,
            is_self_service=False,
            rule="rpm_signature.allowed:abc123",
            components=["odh-operator-v3-3"],
            effective_until="2027-01-01T00:00:00Z",
        )

        assert result["action"] == "confirmation_required"
        assert "keep_broader" in result["detail"]
        assert policy_file.read_text(encoding="utf-8") == SAMPLE_POLICY_CONTENT

    def test_self_service_append(self, tmp_path):
        policy_file = tmp_path / "exceptions.yaml"
        policy_file.write_text("---\n", encoding="utf-8")
        yaml_block = mod.generate_exception_yaml(
            rule="hermetic_task.hermetic",
            components=["odh-dashboard-v3-4"],
            effective_until="2026-12-01T00:00:00Z",
            reference_url="",
            rhoaieng_url=None,
            rhoai_version="rhoai-3.4",
            is_self_service=True,
        )

        result = mod.apply_exception_to_policy_file(
            file_path=policy_file,
            yaml_block=yaml_block,
            is_self_service=True,
            rule="hermetic_task.hermetic",
            components=["odh-dashboard-v3-4"],
            effective_until="2026-12-01T00:00:00Z",
        )

        assert result["action"] == "appended"
        content = policy_file.read_text(encoding="utf-8")
        assert content.startswith("---\n")
        assert "- value: hermetic_task.hermetic" in content


class TestRemoveExceptionFromPolicyFile:
    def test_removes_scoped_exception_with_comments(self, tmp_path):
        policy_file = tmp_path / "policy.yaml"
        policy_file.write_text(SAMPLE_POLICY_CONTENT, encoding="utf-8")

        result = mod.remove_exception_from_policy_file(
            file_path=policy_file,
            rule="hermetic_task.hermetic",
            effective_until="2026-12-01T00:00:00Z",
            components=["odh-dashboard-v3-4", "odh-model-v3-4"],
        )

        assert result["action"] == "removed"
        assert result["lines_removed"] > 0
        content = policy_file.read_text(encoding="utf-8")
        assert "hermetic_task.hermetic" not in content
        assert "RHOAIENG-100" not in content
        assert "rpm_signature.allowed:abc123" in content

    def test_removes_unscoped_exception(self, tmp_path):
        policy_file = tmp_path / "policy.yaml"
        policy_file.write_text(SAMPLE_POLICY_CONTENT, encoding="utf-8")

        result = mod.remove_exception_from_policy_file(
            file_path=policy_file,
            rule="rpm_signature.allowed:abc123",
            effective_until="2025-06-01T00:00:00Z",
            components=None,
        )

        assert result["action"] == "removed"
        content = policy_file.read_text(encoding="utf-8")
        assert "rpm_signature.allowed:abc123" not in content
        assert "hermetic_task.hermetic" in content

    def test_not_found_when_no_match(self, tmp_path):
        policy_file = tmp_path / "policy.yaml"
        policy_file.write_text(SAMPLE_POLICY_CONTENT, encoding="utf-8")

        result = mod.remove_exception_from_policy_file(
            file_path=policy_file,
            rule="hermetic_task.hermetic",
            effective_until="2099-01-01T00:00:00Z",
            components=["odh-dashboard-v3-4", "odh-model-v3-4"],
        )

        assert result["action"] == "not_found"
        assert "No matching exception block found" in result["detail"]


class TestMrTitleEnvPrefix:
    """Tests for [prod]/[stage] prefix in MR titles."""

    def test_prod_prefix(self):
        title = build_mr_title("hermetic_task.hermetic", "rhoai-3.3", environment="prod")
        assert title.startswith("[prod] [RHOAI]")

    def test_stage_prefix(self):
        title = build_mr_title("hermetic_task.hermetic", "rhoai-3.3", environment="stage")
        assert title.startswith("[stage] [RHOAI]")

    def test_vendor_tag_with_env_prefix(self):
        title = build_mr_title("rpm_signature.allowed:abc", "rhoai-3.4", vendor_tag="AMD", environment="prod")
        assert title.startswith("[AMD] [prod]")

    def test_consolidated_prod_prefix(self):
        specs = [{"version": "rhoai-3.3"}, {"version": "rhoai-3.4"}]
        title = build_mr_title_consolidated("hermetic_task.hermetic", specs, environment="prod")
        assert title.startswith("[prod] [RHOAI]")

    def test_consolidated_stage_prefix(self):
        specs = [{"version": "rhoai-3.3"}]
        title = build_mr_title_consolidated("hermetic_task.hermetic", specs, environment="stage")
        assert title.startswith("[stage] [RHOAI]")


class TestSyncMrDescription:
    """_sync_mr_description must update title + description on the open MR."""

    @patch("create_gitlab_mr.gitlab_ops")
    def test_updates_existing_mr(self, mock_ops):
        mock_ops.find_mr.return_value = [{"mr_iid": 42, "mr_url": "https://gitlab.example.com/mr/42"}]
        mock_ops.update_mr.return_value = {"mr_url": "https://gitlab.example.com/mr/42"}

        result = mod._sync_mr_description("my-branch", "New Title", "New body text")

        mock_ops.find_mr.assert_called_once_with(mod.GITLAB_PROJECT, source_branch="my-branch", state="opened")
        mock_ops.update_mr.assert_called_once_with(
            mod.GITLAB_PROJECT, 42, title="New Title", description="New body text"
        )
        assert result == {"mr_url": "https://gitlab.example.com/mr/42"}

    @patch("create_gitlab_mr.gitlab_ops")
    def test_returns_none_when_no_mr_found(self, mock_ops):
        mock_ops.find_mr.return_value = []

        result = mod._sync_mr_description("nonexistent-branch", "Title", "Body")

        assert result is None
        mock_ops.update_mr.assert_not_called()

    @patch("create_gitlab_mr.gitlab_ops")
    def test_returns_none_when_find_mr_errors(self, mock_ops):
        mock_ops.find_mr.return_value = [{"error": "API failure"}]

        result = mod._sync_mr_description("my-branch", "Title", "Body")

        assert result is None
        mock_ops.update_mr.assert_not_called()


class TestMrBodyContent:
    """MR body builders must include all version/component details."""

    def test_consolidated_body_lists_all_versions(self):
        specs = [
            {"version": "rhoai-3.3", "components": ["comp-v3-3"], "effective_until": "2026-10-01T00:00:00Z"},
            {"version": "rhoai-3.4", "components": ["comp-v3-4"], "effective_until": "2026-08-01T00:00:00Z"},
            {"version": "rhoai-3.5-ea.1", "components": ["comp-v3-5-ea-1"], "effective_until": "2026-10-05T00:00:00Z"},
        ]
        body = build_mr_body_consolidated(
            rule="rpm_signature.allowed:abc",
            version_specs=specs,
            target_file="config/test/registry-rhoai-prod.yaml",
        )
        assert "`rhoai-3.3`" in body
        assert "`rhoai-3.4`" in body
        assert "`rhoai-3.5-ea.1`" in body
        assert "`comp-v3-3`" in body
        assert "`comp-v3-4`" in body
        assert "`comp-v3-5-ea-1`" in body
        assert "2026-10-05T00:00:00Z" in body

    def test_single_body_includes_components(self):
        body = build_mr_body(
            rule="hermetic_task.hermetic",
            components=["dash-v3-4", "model-v3-4"],
            rhoai_version="rhoai-3.4",
            effective_until="2026-12-01T00:00:00Z",
            target_file="config/test/registry-rhoai-prod.yaml",
        )
        assert "`dash-v3-4`" in body
        assert "`model-v3-4`" in body
        assert "`rhoai-3.4`" in body


class TestValidateRepoRelativePath:
    """_validate_repo_relative_path rejects traversal and absolute paths."""

    def test_normal_relative_path_passes(self):
        result = mod._validate_repo_relative_path("config/cluster/product/registry-rhoai-prod.yaml")
        assert result == "config/cluster/product/registry-rhoai-prod.yaml"

    def test_normalizes_redundant_separators(self):
        result = mod._validate_repo_relative_path("config//cluster///file.yaml")
        assert result == "config/cluster/file.yaml"

    def test_normalizes_safe_dotdot(self):
        result = mod._validate_repo_relative_path("config/a/../b/file.yaml")
        assert result == "config/b/file.yaml"

    def test_rejects_absolute_path(self):
        with pytest.raises(ValueError, match="not repo-relative"):
            mod._validate_repo_relative_path("/etc/passwd")

    def test_rejects_dotdot_escaping_root(self):
        with pytest.raises(ValueError, match="not repo-relative"):
            mod._validate_repo_relative_path("../../etc/passwd")

    def test_rejects_deep_traversal(self):
        with pytest.raises(ValueError, match="not repo-relative"):
            mod._validate_repo_relative_path("config/../../etc/passwd")

    def test_rejects_bare_dotdot(self):
        with pytest.raises(ValueError, match="not repo-relative"):
            mod._validate_repo_relative_path("..")

    def test_exceptions_dir_passes(self):
        result = mod._validate_repo_relative_path("exceptions/registry-rhoai-prod.yaml")
        assert result == "exceptions/registry-rhoai-prod.yaml"

    def test_dot_path_passes(self):
        result = mod._validate_repo_relative_path("./config/file.yaml")
        assert result == "config/file.yaml"


class TestGetTargetFilePathValidation:
    """get_target_file validates the resolved path."""

    def test_rejects_traversal_in_policy_dir(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "/etc/evil")
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_FILES", raising=False)
        with pytest.raises(ValueError, match="not repo-relative"):
            mod.get_target_file("registry", "prod", is_self_service=False)

    def test_rejects_dotdot_in_policy_dir(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "../../etc")
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_FILES", raising=False)
        with pytest.raises(ValueError, match="not repo-relative"):
            mod.get_target_file("registry", "prod", is_self_service=False)


def _completed(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


def _repo_fixture(tmp_path, target="config/test/policy.yaml", content=SAMPLE_POLICY_CONTENT):
    workdir = tmp_path / "work"
    policy = workdir / "repo" / target
    policy.parent.mkdir(parents=True)
    policy.write_text(content, encoding="utf-8")
    return workdir, policy


def _run_git_success(*_args, **_kwargs):
    return _completed()


def _subprocess_results(*results):
    iterator = iter(results)
    return lambda *_args, **_kwargs: next(iterator)


class TestPrivateHelpers:
    def test_environment_and_token_helpers(self, monkeypatch):
        monkeypatch.setattr(mod.gitlab_ops, "discover_token", lambda _host: "discovered")
        assert mod._get_gitlab_token() == "discovered"
        monkeypatch.setattr(mod.gitlab_ops, "discover_token", lambda _host: None)
        monkeypatch.setenv("GITLAB_TOKEN", "fallback")
        assert mod._get_gitlab_token() == "fallback"
        assert mod._get_authenticated_repo_url("group/project") == f"https://{mod.GITLAB_HOST}/group/project.git"

        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "custom/policies")
        assert mod._get_conforma_policy_dir() == "custom/policies"
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_DIR")
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "cluster.example")
        assert mod._get_conforma_policy_dir().endswith("config/cluster.example/product/EnterpriseContractPolicy")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", " a.yaml, ,b.yaml ")
        assert mod._get_discovered_ec_files() == ["a.yaml", "b.yaml"]
        monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", " a.yaml, ,b.yaml ")
        assert mod._get_discovered_self_service_files() == ["a.yaml", "b.yaml"]
        assert mod._get_application_slug() == "rhoai"

    def test_effective_until_and_branch_helpers(self):
        assert mod._update_effective_until_in_content('effectiveUntil: "old"', 0, "new") == 'effectiveUntil: "new"'
        assert mod._update_effective_until_in_content("effectiveUntil: old", 0, "new") == 'effectiveUntil: "new"'
        assert (
            mod._make_branch_name("a.rule:with-long-name", "rhoai-3.4", [])
            == "conforma-exception/a-rule-with-long-name/unknown-3.4"
        )
        assert mod._make_branch_name_consolidated("a.rule", [{"components": []}]) == "conforma-exception/a-rule/unknown"
        assert (
            mod._extract_mr_url("created https://gitlab.example.com/group/project/-/merge_requests/7")
            == "https://gitlab.example.com/group/project/-/merge_requests/7"
        )
        assert mod._extract_mr_url("no url") is None
        assert mod._extract_fork_project(f"created https://{mod.GITLAB_HOST}/user/project.git ") == "user/project"
        assert mod._extract_fork_project("no fork") is None

    def test_run_git_auth_and_no_auth(self, monkeypatch):
        calls = []
        monkeypatch.setattr(
            mod.gitlab_ops, "run_git", lambda *args, **kwargs: calls.append((args, kwargs)) or _completed()
        )
        monkeypatch.setattr(mod, "_get_gitlab_token", lambda: "secret")
        mod._run_git(["git", "clone", "url", "dest"])
        assert "http.extraheader=Authorization: Bearer secret" in calls[0][0][0]
        mod._run_git(["git", "status"])
        assert calls[1][0][0] == ["git", "status"]

    @patch("create_gitlab_mr.gitlab_ops")
    def test_ensure_fork_paths(self, mock_ops, tmp_path):
        mock_run = mock_ops.run_git
        with patch(
            "create_gitlab_mr.subprocess.run", return_value=_completed(stdout=f"https://{mod.GITLAB_HOST}/u/p.git")
        ):
            assert mod._ensure_fork(tmp_path) == f"https://{mod.GITLAB_HOST}/u/p.git"
        with patch(
            "create_gitlab_mr.subprocess.run",
            side_effect=[_completed(stdout="already exists"), _completed(stdout="Logged in to host as alice")],
        ):
            assert mod._ensure_fork(tmp_path) == f"https://{mod.GITLAB_HOST}/alice/konflux-release-data.git"
        with patch("create_gitlab_mr.subprocess.run", return_value=_completed(stderr="failure")):
            assert mod._ensure_fork(tmp_path) is None
        assert mock_run is not None


class TestCreateMrOrchestration:
    def test_dry_run(self):
        result = mod.create_mr(
            "hermetic_task.hermetic",
            ["component"],
            "2027-01-01",
            "ref",
            None,
            "rhoai-3.4",
            "prod",
            False,
            policy_file="config/policy.yaml",
            dry_run=True,
        )
        assert result["status"] == "dry_run"

    def test_missing_policy_file(self, tmp_path, monkeypatch):
        workdir = tmp_path / "work"
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with patch("create_gitlab_mr._run_git", side_effect=_run_git_success):
            result = mod.create_mr(
                "rule",
                ["component"],
                "until",
                "ref",
                None,
                "rhoai-3.4",
                "prod",
                False,
                policy_file="config/missing.yaml",
            )
        assert result["status"] == "failed"

    def test_confirmation_required_and_applied_paths(self, tmp_path, monkeypatch):
        workdir, policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        yaml_loader = staticmethod(lambda _text: [{"value": "rule", "componentNames": ["component"]}])
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch.object(mod, "_mutation_yaml", return_value=type("Y", (), {"load": yaml_loader})()),
            patch.object(mod, "_mutation_record", return_value=[]),
            patch.object(mod, "preview_policy_mutation", return_value={"status": "confirmation_required"}),
        ):
            result = mod.create_mr(
                "rule",
                ["component"],
                "until",
                "ref",
                None,
                "rhoai-3.4",
                "prod",
                False,
                policy_file="config/test/policy.yaml",
            )
        assert result["status"] == "confirmation_required"
        policy.parent.mkdir(parents=True, exist_ok=True)
        policy.write_text(SAMPLE_POLICY_CONTENT, encoding="utf-8")

        subprocess_results = _subprocess_results(
            _completed(), _completed(stdout=f"https://{mod.GITLAB_HOST}/x/-/merge_requests/1")
        )
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch.object(mod, "_mutation_yaml", return_value=type("Y", (), {"load": yaml_loader})()),
            patch.object(mod, "_mutation_record", return_value=[]),
            patch.object(mod, "preview_policy_mutation", return_value={"status": "applied"}),
            patch.object(mod, "apply_policy_mutation", return_value={"status": "applied"}),
            patch("create_gitlab_mr.subprocess.run", side_effect=subprocess_results),
        ):
            result = mod.create_mr(
                "rule",
                ["component"],
                "until",
                "ref",
                None,
                "rhoai-3.4",
                "prod",
                False,
                policy_file="config/test/policy.yaml",
            )
        assert result["status"] == "created"

    def test_self_service_extended_success_and_git_failure(self, tmp_path, monkeypatch):
        workdir, _policy = _repo_fixture(tmp_path, "exceptions/policy.yaml")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch(
                "create_gitlab_mr.subprocess.run",
                side_effect=_subprocess_results(
                    _completed(), _completed(stdout="https://gitlab.example.com/x/-/merge_requests/2")
                ),
            ),
        ):
            result = mod.create_mr(
                "hermetic_task.hermetic",
                ["odh-dashboard-v3-4", "odh-model-v3-4"],
                "2027-01-01",
                "ref",
                "eng",
                "rhoai-3.4",
                "prod",
                True,
                policy_file="exceptions/policy.yaml",
                exception_risk="risk",
                exception_remediation="fix",
            )
        assert result["status"] == "created"

        with patch("create_gitlab_mr._run_git", side_effect=subprocess.CalledProcessError(1, "git", output="bad")):
            result = mod.create_mr(
                "rule",
                ["component"],
                "until",
                "ref",
                None,
                "rhoai-3.4",
                "prod",
                True,
                policy_file="exceptions/policy.yaml",
            )
        assert result["status"] == "failed"

    def test_push_fork_failure_and_glab_failure(self, tmp_path, monkeypatch):
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        common = dict(
            rule="rule",
            components=["component"],
            effective_until="until",
            reference_url="ref",
            rhoaieng_url=None,
            rhoai_version="rhoai-3.4",
            environment="prod",
            is_self_service=False,
            policy_file="config/test/policy.yaml",
        )
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch.object(
                mod,
                "_mutation_yaml",
                return_value=type("Y", (), {"load": staticmethod(lambda _text: [{"value": "rule"}])})(),
            ),
            patch.object(mod, "_mutation_record", return_value=[]),
            patch.object(mod, "preview_policy_mutation", return_value={"status": "applied"}),
            patch.object(mod, "apply_policy_mutation", return_value={"status": "applied"}),
            patch.object(mod, "_ensure_fork", return_value=None),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="push bad")),
        ):
            assert mod.create_mr(**common)["status"] == "failed"


def _prepare_workflow(monkeypatch, tmp_path, target="config/test/policy.yaml", content=SAMPLE_POLICY_CONTENT):
    workdir, policy = _repo_fixture(tmp_path, target, content)
    monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
    monkeypatch.setattr(mod, "_run_git", _run_git_success)
    return workdir, policy


class TestUpdateMrOrchestration:
    def test_dry_missing_and_git_failure(self, tmp_path, monkeypatch):
        result = mod.update_mr(
            "branch",
            "rule",
            ["component"],
            "until",
            "ref",
            None,
            "rhoai-3.4",
            "prod",
            False,
            policy_file="config/p.yaml",
            dry_run=True,
        )
        assert result["status"] == "dry_run"
        workdir, _ = _prepare_workflow(monkeypatch, tmp_path)
        with patch.object(
            mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "applied"}
        ):
            assert (
                mod.update_mr(
                    "branch",
                    "rule",
                    ["component"],
                    "until",
                    "ref",
                    None,
                    "rhoai-3.4",
                    "prod",
                    False,
                    policy_file="config/test/missing.yaml",
                )["status"]
                == "failed"
            )
        with patch.object(mod, "_run_git", side_effect=subprocess.CalledProcessError(1, "git", output="out")):
            assert (
                mod.update_mr(
                    "branch",
                    "rule",
                    ["component"],
                    "until",
                    "ref",
                    None,
                    "rhoai-3.4",
                    "prod",
                    False,
                    policy_file="config/test/policy.yaml",
                )["status"]
                == "failed"
            )
        assert workdir.name == "work"

    def test_success_push_failure_and_sync_fallback(self, tmp_path, monkeypatch):
        _prepare_workflow(monkeypatch, tmp_path)
        with (
            patch.object(
                mod, "apply_exception_to_policy_file", return_value={"action": "extended", "detail": "applied"}
            ),
            patch(
                "create_gitlab_mr.subprocess.run",
                return_value=_completed(stdout="https://gitlab.example/merge_requests/4"),
            ),
            patch.object(mod, "_sync_mr_description", return_value=None),
        ):
            result = mod.update_mr(
                "branch",
                "rule",
                ["component"],
                "until",
                "ref",
                None,
                "rhoai-3.4",
                "prod",
                False,
                policy_file="config/test/policy.yaml",
                exception_risk="risk",
                exception_remediation="fix",
            )
        assert result["status"] == "updated"

        _prepare_workflow(monkeypatch, tmp_path / "push")
        with (
            patch.object(
                mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "applied"}
            ),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="push failed")),
        ):
            assert (
                mod.update_mr(
                    "branch",
                    "rule",
                    ["component"],
                    "until",
                    "ref",
                    None,
                    "rhoai-3.4",
                    "prod",
                    False,
                    policy_file="config/test/policy.yaml",
                )["status"]
                == "failed"
            )

        _prepare_workflow(monkeypatch, tmp_path / "fallback")
        with (
            patch.object(
                mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "applied"}
            ),
            patch(
                "create_gitlab_mr.subprocess.run",
                return_value=_completed(stdout="https://gitlab.example/merge_requests/4"),
            ),
            patch.object(mod, "_sync_mr_description", return_value={"mr_url": "https://gitlab.example/sync"}),
        ):
            result = mod.update_mr(
                "branch",
                "rule",
                ["component"],
                "until",
                "ref",
                None,
                "rhoai-3.4",
                "prod",
                False,
                policy_file="config/test/policy.yaml",
            )
        assert result["mr_url"] is None or result["status"] == "updated"


class TestConsolidatedOrchestration:
    SPECS = [
        {"version": "rhoai-3.3", "components": ["component-a"], "effective_until": "2027-01-01"},
        {"version": "rhoai-3.4", "components": ["component-b"], "effective_until": "2027-02-01"},
    ]

    def test_empty_and_dry_run_modes(self):
        assert mod.create_consolidated_mr("rule", [], "ref", None, "prod", False)["status"] == "failed"
        assert mod.update_consolidated_mr("branch", "rule", [], "ref", None, "prod", False)["status"] == "failed"
        assert (
            mod.create_consolidated_mr(
                "rule", self.SPECS, "ref", "eng", "prod", False, policy_file="config/p.yaml", dry_run=True
            )["status"]
            == "dry_run"
        )
        assert (
            mod.update_consolidated_mr(
                "branch", "rule", self.SPECS, "ref", "eng", "prod", False, policy_file="config/p.yaml", dry_run=True
            )["status"]
            == "dry_run"
        )

    def test_create_consolidated_success_fork_and_failures(self, tmp_path, monkeypatch):
        _prepare_workflow(monkeypatch, tmp_path)
        with (
            patch.object(
                mod,
                "apply_exception_to_policy_file",
                side_effect=[{"action": "appended", "detail": "applied"}, {"action": "extended", "detail": "extended"}],
            ),
            patch(
                "create_gitlab_mr.subprocess.run",
                return_value=_completed(stdout="https://gitlab.example/merge_requests/5"),
            ),
        ):
            result = mod.create_consolidated_mr(
                "rule",
                self.SPECS,
                "ref",
                "eng",
                "prod",
                False,
                policy_file="config/test/policy.yaml",
                exception_risk="risk",
                exception_remediation="fix",
            )
        assert result["status"] == "created"

        _prepare_workflow(monkeypatch, tmp_path / "fork")
        with (
            patch.object(
                mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "applied"}
            ),
            patch.object(mod, "_ensure_fork", return_value=f"https://{mod.GITLAB_HOST}/u/p.git"),
            patch(
                "create_gitlab_mr.subprocess.run",
                side_effect=[
                    _completed(1, stderr="push"),
                    _completed(),
                    _completed(stdout="https://gitlab.example/merge_requests/5"),
                ],
            ),
        ):
            assert (
                mod.create_consolidated_mr(
                    "rule", self.SPECS, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
                )["status"]
                == "created"
            )

        _prepare_workflow(monkeypatch, tmp_path / "missing")
        with patch.object(
            mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "applied"}
        ):
            assert (
                mod.create_consolidated_mr(
                    "rule", self.SPECS, "ref", None, "prod", False, policy_file="config/test/no.yaml"
                )["status"]
                == "failed"
            )

    def test_update_consolidated_success_push_failure_and_exception(self, tmp_path, monkeypatch):
        _prepare_workflow(monkeypatch, tmp_path)
        with (
            patch.object(
                mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "applied"}
            ),
            patch(
                "create_gitlab_mr.subprocess.run",
                return_value=_completed(stdout="https://gitlab.example/merge_requests/6"),
            ),
            patch.object(mod, "_sync_mr_description", return_value={"mr_url": "https://gitlab.example/sync"}),
        ):
            result = mod.update_consolidated_mr(
                "branch", "rule", self.SPECS, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
            )
        assert result["status"] == "updated"
        _prepare_workflow(monkeypatch, tmp_path / "push")
        with (
            patch.object(
                mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "applied"}
            ),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="push")),
        ):
            assert (
                mod.update_consolidated_mr(
                    "branch", "rule", self.SPECS, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
                )["status"]
                == "failed"
            )
        _prepare_workflow(monkeypatch, tmp_path / "error")
        with patch.object(mod, "_run_git", side_effect=subprocess.CalledProcessError(1, "git", output="error")):
            assert (
                mod.update_consolidated_mr(
                    "branch", "rule", self.SPECS, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
                )["status"]
                == "failed"
            )


class TestRemoveExpiredOrchestration:
    def test_clone_and_file_validation_paths(self, tmp_path, monkeypatch):
        assert (
            mod.remove_expired_mr(
                "rule", "until", "rhoai-3.4", "prod", policy_file="config/missing.yaml", clone_dir=str(tmp_path)
            )["status"]
            == "failed"
        )
        with patch.object(mod, "_run_git", side_effect=subprocess.CalledProcessError(1, "clone", output="clone error")):
            assert (
                mod.remove_expired_mr("rule", "until", "rhoai-3.4", "prod", policy_file="config/p.yaml")["status"]
                == "failed"
            )

    def test_not_found_dry_run_and_success(self, tmp_path, monkeypatch):
        repo = tmp_path / "repo"
        policy = repo / "config/p.yaml"
        policy.parent.mkdir(parents=True)
        policy.write_text(SAMPLE_POLICY_CONTENT, encoding="utf-8")
        with patch.object(
            mod, "remove_exception_from_policy_file", return_value={"action": "not_found", "detail": "none"}
        ):
            assert (
                mod.remove_expired_mr(
                    "rule", "until", "rhoai-3.4", "prod", clone_dir=str(repo), policy_file="config/p.yaml"
                )["status"]
                == "not_found"
            )
        with patch.object(mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "ok"}):
            assert (
                mod.remove_expired_mr(
                    "rule", "until", "rhoai-3.4", "prod", clone_dir=str(repo), policy_file="config/p.yaml", dry_run=True
                )["status"]
                == "dry_run"
            )
        with (
            patch.object(mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "ok"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch(
                "create_gitlab_mr.subprocess.run",
                return_value=_completed(stdout="https://gitlab.example/merge_requests/7"),
            ),
        ):
            assert (
                mod.remove_expired_mr(
                    "rule",
                    "until",
                    "rhoai-3.4",
                    "prod",
                    clone_dir=str(repo),
                    policy_file="config/p.yaml",
                    reference_url="ref",
                )["status"]
                == "created"
            )

    def test_remove_failures_and_fork(self, tmp_path, monkeypatch):
        repo = tmp_path / "repo"
        policy = repo / "config/p.yaml"
        policy.parent.mkdir(parents=True)
        policy.write_text(SAMPLE_POLICY_CONTENT, encoding="utf-8")
        with (
            patch.object(mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "ok"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch.object(mod, "_ensure_fork", return_value=None),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="push")),
        ):
            assert (
                mod.remove_expired_mr(
                    "rule", "until", "rhoai-3.4", "prod", clone_dir=str(repo), policy_file="config/p.yaml"
                )["status"]
                == "failed"
            )
        with (
            patch.object(mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "ok"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch(
                "create_gitlab_mr.subprocess.run",
                side_effect=[_completed(1, stderr="push"), _completed(1, stderr="glab")],
            ),
            patch.object(mod, "_ensure_fork", return_value=f"https://{mod.GITLAB_HOST}/u/p.git"),
        ):
            assert (
                mod.remove_expired_mr(
                    "rule", "until", "rhoai-3.4", "prod", clone_dir=str(repo), policy_file="config/p.yaml"
                )["status"]
                == "failed"
            )


def _version_specs():
    return [
        {"version": "rhoai-3.4", "components": ["component-a"], "effective_until": "2027-01-01"},
        {"version": "rhoai-3.5", "components": ["component-b"], "effective_until": "2027-02-01"},
    ]


class TestRemainingWorkflowCoverage:
    def test_update_mr_dry_run_and_failure_paths(self, tmp_path, monkeypatch):
        result = mod.update_mr(
            "branch", "rule", ["component"], "until", "ref", None, "rhoai-3.4", "prod", False, dry_run=True
        )
        assert result["status"] == "dry_run"
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="force push failed")),
        ):
            result = mod.update_mr(
                "branch",
                "rule",
                ["component"],
                "until",
                "ref",
                None,
                "rhoai-3.4",
                "prod",
                False,
                policy_file="config/test/policy.yaml",
            )
        assert result["status"] == "failed"
        with patch(
            "create_gitlab_mr._run_git", side_effect=subprocess.CalledProcessError(1, "git", output="git failed")
        ):
            result = mod.update_mr(
                "branch",
                "rule",
                ["component"],
                "until",
                "ref",
                None,
                "rhoai-3.4",
                "prod",
                False,
                policy_file="config/test/policy.yaml",
            )
        assert result["status"] == "failed"

    def test_update_mr_success_sync_fallback(self, tmp_path, monkeypatch):
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(stdout="push output")),
            patch.object(mod, "_sync_mr_description", return_value={"mr_url": "https://gitlab.example/mr/1"}),
        ):
            result = mod.update_mr(
                "branch",
                "rule",
                ["component"],
                "until",
                "ref",
                None,
                "rhoai-3.4",
                "prod",
                True,
                policy_file="config/test/policy.yaml",
            )
        assert result["status"] == "updated"

    def test_consolidated_create_and_update_dry_run(self, tmp_path, monkeypatch):
        specs = _version_specs()
        assert mod.create_consolidated_mr("rule", [], "ref", None, "prod", False)["status"] == "failed"
        assert mod.update_consolidated_mr("branch", "rule", [], "ref", None, "prod", False)["status"] == "failed"
        assert (
            mod.create_consolidated_mr("rule", specs, "ref", None, "prod", False, dry_run=True)["status"] == "dry_run"
        )
        assert (
            mod.update_consolidated_mr("branch", "rule", specs, "ref", None, "prod", False, dry_run=True)["status"]
            == "dry_run"
        )
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="push failed")),
        ):
            result = mod.create_consolidated_mr(
                "rule", specs, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
            )
        assert result["status"] == "failed"

    def test_consolidated_success_and_missing_file(self, tmp_path, monkeypatch):
        specs = _version_specs()
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        subprocess_results = _subprocess_results(
            _completed(), _completed(stdout="https://gitlab.example/m/-/merge_requests/4")
        )
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", side_effect=subprocess_results),
        ):
            result = mod.create_consolidated_mr(
                "rule", specs, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
            )
        assert result["status"] == "created"
        workdir, _policy = _repo_fixture(tmp_path, target="other.yaml")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with patch("create_gitlab_mr._run_git", side_effect=_run_git_success):
            result = mod.update_consolidated_mr(
                "branch", "rule", specs, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
            )
        assert result["status"] == "failed"

    def test_remove_expired_all_paths(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "PROVENANCE_SKILL", "test-skill", raising=False)
        monkeypatch.setattr(mod, "PROVENANCE_REPO", "test/repo", raising=False)
        workdir, policy = _repo_fixture(tmp_path, target="config/test/policy.yaml")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        assert (
            mod.remove_expired_mr(
                "unknown",
                "until",
                "rhoai-3.4",
                "prod",
                clone_dir=str(workdir / "repo"),
                policy_file="config/test/policy.yaml",
            )["status"]
            == "not_found"
        )
        with patch.object(
            mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
        ):
            assert (
                mod.remove_expired_mr(
                    "hermetic_task.hermetic",
                    "2026-12-01T00:00:00Z",
                    "rhoai-3.4",
                    "prod",
                    ["odh-dashboard-v3-4", "odh-model-v3-4"],
                    clone_dir=str(workdir / "repo"),
                    policy_file="config/test/policy.yaml",
                    dry_run=True,
                )["status"]
                == "dry_run"
            )
        policy.write_text("header:\n", encoding="utf-8")
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="push failed")),
            patch.object(mod, "_ensure_fork", return_value=None),
        ):
            with patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
            ):
                result = mod.remove_expired_mr(
                    "hermetic_task.hermetic",
                    "2026-12-01T00:00:00Z",
                    "rhoai-3.4",
                    "prod",
                    ["odh-dashboard-v3-4", "odh-model-v3-4"],
                    clone_dir=str(workdir / "repo"),
                    policy_file="config/test/policy.yaml",
                )
        assert result["status"] == "failed"

    def test_modernize_paths(self, tmp_path, monkeypatch):
        specs = _version_specs()
        assert mod.modernize_exception_mr("rule", "old", [], "prod")["status"] == "failed"
        workdir, policy = _repo_fixture(tmp_path, target="config/test/policy.yaml")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with patch("create_gitlab_mr._run_git", side_effect=_run_git_success):
            result = mod.modernize_exception_mr("rule", "old", specs, "prod", policy_file="config/test/policy.yaml")
        assert result["status"] == "failed"
        workdir, policy = _repo_fixture(tmp_path, target="config/test/policy.yaml")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch("create_gitlab_mr._run_git", side_effect=_run_git_success),
            patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
            ),
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
        ):
            result = mod.modernize_exception_mr(
                "rpm_signature.allowed:abc123",
                "2025-06-01T00:00:00Z",
                specs,
                "prod",
                policy_file="config/test/policy.yaml",
                dry_run=True,
            )
        assert result["status"] == "dry_run"


class TestCommandLineCoverage:
    def _args(self, **overrides):
        values = dict(
            remove_expired_exception=False,
            modernize_expired_exception=False,
            rule="rule.x",
            effective_until="until",
            rhoai_version="rhoai-3.4",
            reference_url="ref",
            environment="prod",
            components="a,b",
            version_specs_json=None,
            clone_dir=None,
            policy_file=None,
            dry_run=True,
            self_service=False,
            rhoaieng_url=None,
            reference_title=None,
            spreadsheet_url=None,
            vendor_tag=None,
            update_mr=None,
            image_ref=None,
            template=None,
            justification=None,
            remediation_plan_url=None,
            exception_risk=None,
            exception_remediation=None,
            policy_selection=[],
        )
        values.update(overrides)
        return type("Args", (), values)()

    def test_main_validation_and_single_dispatch(self, monkeypatch, capsys):
        monkeypatch.setattr(
            mod,
            "parse_args",
            lambda: self._args(remove_expired_exception=True, effective_until=None, rhoai_version=None),
        )
        assert mod.main() == 1
        monkeypatch.setattr(
            mod, "parse_args", lambda: self._args(modernize_expired_exception=True, version_specs_json=None)
        )
        assert mod.main() == 1
        monkeypatch.setattr(mod, "parse_args", lambda: self._args(reference_url=None))
        assert mod.main() == 1
        monkeypatch.setattr(mod, "parse_args", lambda: self._args(components=None))
        assert mod.main() == 1
        monkeypatch.setattr(mod, "parse_args", lambda: self._args(policy_selection=["bad-selection"]))
        monkeypatch.setattr(mod, "create_mr", lambda **_: {"status": "dry_run"})
        assert mod.main() == 1
        assert "required" in capsys.readouterr().err

    def test_main_remove_modernize_and_consolidated(self, monkeypatch, capsys):
        monkeypatch.setattr(mod, "parse_args", lambda: self._args(remove_expired_exception=True, components="a,b"))
        monkeypatch.setattr(mod, "remove_expired_mr", lambda **_: {"status": "not_found"})
        assert mod.main() == 0
        monkeypatch.setattr(
            mod, "parse_args", lambda: self._args(modernize_expired_exception=True, version_specs_json="[]")
        )
        monkeypatch.setattr(mod, "modernize_exception_mr", lambda **_: {"status": "dry_run"})
        assert mod.main() == 0
        monkeypatch.setattr(mod, "parse_args", lambda: self._args(version_specs_json="[]"))
        monkeypatch.setattr(mod, "create_consolidated_mr", lambda **_: {"status": "dry_run"})
        assert mod.main() == 0
        assert capsys.readouterr().out


class TestDeepBranchCoverage:
    def test_commit_helpers_and_environment_fallbacks(self, monkeypatch):
        assert "RHOAIENG" in mod._build_commit_message_extend(
            "r", ["c"], "v", "u", "eng", "ref", "sheet", "file", "risk", "fix"
        )
        assert "Reference" in mod._build_commit_message_remove("r", "v", "u", ["c"], "ref", "file")
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_DIR", raising=False)
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        assert mod._get_conforma_policy_dir() == mod._CONFORMA_POLICY_DIR
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", ",")
        monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", ",")
        assert mod._get_discovered_ec_files() == []
        assert mod._get_discovered_self_service_files() == []

    def test_create_mr_mutation_decisions_and_fork(self, tmp_path, monkeypatch):
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        common = dict(
            rule="rule",
            components=["component"],
            effective_until="until",
            reference_url="ref",
            rhoaieng_url=None,
            rhoai_version="rhoai-3.4",
            environment="prod",
            is_self_service=False,
            policy_file="config/test/policy.yaml",
        )
        loader = type("Y", (), {"load": staticmethod(lambda _: [{"value": "rule", "componentNames": ["component"]}])})()
        exact = [
            {"value": "rule", "has_component_names": True, "component_names": ["component"], "entry_fingerprint": "fp"}
        ]
        with (
            patch.object(mod, "_mutation_yaml", return_value=loader),
            patch.object(mod, "_mutation_record", return_value=exact),
            patch.object(mod, "preview_policy_mutation", return_value={"status": "applied"}),
            patch.object(mod, "apply_policy_mutation", return_value={"status": "applied"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch(
                "create_gitlab_mr.subprocess.run",
                side_effect=[
                    _completed(1, stderr="push"),
                    _completed(stdout="https://gitlab.example/m/-/merge_requests/9"),
                ],
            ),
            patch.object(mod, "_ensure_fork", return_value="https://fork.git"),
        ):
            result = mod.create_mr(**common)
        assert result["status"] == "created" and result["use_fork"] is True
        with (
            patch.object(mod, "_mutation_yaml", return_value=loader),
            patch.object(mod, "_mutation_record", return_value=[]),
            patch.object(mod, "preview_policy_mutation", return_value={"status": "applied"}),
            patch.object(mod, "apply_policy_mutation", return_value={"status": "failed", "error": "bad"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
        ):
            assert mod.create_mr(**common)["status"] == "failed"

    def test_update_consolidated_real_paths(self, tmp_path, monkeypatch):
        specs = _version_specs()
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch.object(
                mod,
                "apply_exception_to_policy_file",
                side_effect=[{"action": "appended", "detail": "a"}, {"action": "extended", "detail": "e"}],
            ),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch(
                "create_gitlab_mr.subprocess.run",
                return_value=_completed(stdout="https://gitlab.example/m/-/merge_requests/1"),
            ),
            patch.object(mod, "_sync_mr_description", return_value={"mr_url": "https://sync"}),
        ):
            result = mod.update_consolidated_mr(
                "branch", "rule", specs, "ref", "eng", "prod", False, policy_file="config/test/policy.yaml"
            )
        assert result["status"] == "updated"
        workdir, _policy = _repo_fixture(tmp_path / "failure")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "a"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="push")),
        ):
            assert (
                mod.update_consolidated_mr(
                    "branch", "rule", specs, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
                )["status"]
                == "failed"
            )

    def test_remove_expired_clone_and_created_paths(self, tmp_path, monkeypatch):
        repo = tmp_path / "repo"
        policy = repo / "config/p.yaml"
        policy.parent.mkdir(parents=True)
        policy.write_text("header:\n", encoding="utf-8")
        with (
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch.object(mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "ok"}),
            patch(
                "create_gitlab_mr.subprocess.run",
                return_value=_completed(stdout="https://gitlab.example/m/-/merge_requests/2"),
            ),
        ):
            result = mod.remove_expired_mr(
                "rule",
                "until",
                "rhoai-3.4",
                "prod",
                ["component"],
                "ref",
                clone_dir=str(repo),
                policy_file="config/p.yaml",
            )
        assert result["status"] == "created"
        with patch.object(mod, "_run_git", side_effect=subprocess.CalledProcessError(1, "git", output="bad")):
            result = mod.remove_expired_mr("rule", "until", "rhoai-3.4", "prod", policy_file="config/p.yaml")
        assert result["status"] == "failed"

    def test_modernize_complete_dry_run(self, tmp_path, monkeypatch):
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        specs = _version_specs()
        with (
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
            ),
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
        ):
            result = mod.modernize_exception_mr(
                "rule",
                "old",
                specs,
                "prod",
                reference_url="ref",
                rhoaieng_url="eng",
                spreadsheet_url="sheet",
                exception_risk="risk",
                exception_remediation="fix",
                policy_file="config/test/policy.yaml",
                dry_run=True,
            )
        assert result["status"] == "dry_run"

    def test_parse_args_and_main_all_dispatches(self, monkeypatch, capsys):
        parser_args = [
            "prog",
            "--rule",
            "r",
            "--environment",
            "prod",
            "--reference-url",
            "ref",
            "--components",
            "a,b",
            "--effective-until",
            "u",
            "--rhoai-version",
            "rhoai-3.4",
            "--policy-selection",
            "d=c",
        ]
        monkeypatch.setattr("sys.argv", parser_args)
        args = mod.parse_args()
        assert args.rule == "r" and args.policy_selection == ["d=c"]
        base = TestCommandLineCoverage()._args
        monkeypatch.setattr(mod, "parse_args", lambda: base(remove_expired_exception=True))
        monkeypatch.setattr(mod, "remove_expired_mr", lambda **_: {"status": "created"})
        assert mod.main() == 0
        monkeypatch.setattr(mod, "parse_args", lambda: base(modernize_expired_exception=True, version_specs_json="[]"))
        monkeypatch.setattr(mod, "modernize_exception_mr", lambda **_: {"status": "created"})
        assert mod.main() == 0
        monkeypatch.setattr(mod, "parse_args", lambda: base(version_specs_json="[]", update_mr="branch"))
        monkeypatch.setattr(mod, "update_consolidated_mr", lambda **_: {"status": "updated"})
        assert mod.main() == 0
        assert capsys.readouterr().out

    def test_modernize_non_dry_run_and_main_single_template(self, tmp_path, monkeypatch, capsys):
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        specs = _version_specs()
        with (
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
            ),
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
            patch(
                "create_gitlab_mr.subprocess.run",
                side_effect=[
                    _completed(stdout="push"),
                    _completed(stdout="https://gitlab.example/m/-/merge_requests/3"),
                ],
            ),
        ):
            result = mod.modernize_exception_mr(
                "rule",
                "old",
                specs,
                "prod",
                reference_url="ref",
                rhoaieng_url="eng",
                policy_file="config/test/policy.yaml",
            )
        assert result["status"] == "created"

        args = TestCommandLineCoverage()._args(
            template="dev_preview",
            exception_risk=None,
            exception_remediation=None,
            components="a",
            version_specs_json=None,
        )
        monkeypatch.setattr(mod, "parse_args", lambda: args)
        monkeypatch.setattr(mod, "create_mr", lambda **_: {"status": "created"})
        with patch("create_jira_ticket.resolve_template", return_value={"risk": "risk", "remediation": "remediation"}):
            assert mod.main() == 0
        assert capsys.readouterr().out

    def test_main_single_update_and_selection_errors(self, monkeypatch, capsys):
        args = TestCommandLineCoverage()._args(policy_selection=["bad"])
        monkeypatch.setattr(mod, "parse_args", lambda: args)
        assert mod.main() == 1
        args = TestCommandLineCoverage()._args(policy_selection=["=choice"])
        monkeypatch.setattr(mod, "parse_args", lambda: args)
        assert mod.main() == 1
        args = TestCommandLineCoverage()._args(policy_selection=["decision="])
        monkeypatch.setattr(mod, "parse_args", lambda: args)
        assert mod.main() == 1
        args = TestCommandLineCoverage()._args(update_mr="branch")
        monkeypatch.setattr(mod, "parse_args", lambda: args)
        monkeypatch.setattr(mod, "update_mr", lambda **_: {"status": "updated"})
        assert mod.main() == 0
        assert capsys.readouterr().err

    def test_remaining_main_validation_and_creation_failures(self, monkeypatch, capsys):
        args = TestCommandLineCoverage()._args(modernize_expired_exception=True, rule=None)
        monkeypatch.setattr(mod, "parse_args", lambda: args)
        assert mod.main() == 1
        args = TestCommandLineCoverage()._args(modernize_expired_exception=True, version_specs_json=None)
        monkeypatch.setattr(mod, "parse_args", lambda: args)
        assert mod.main() == 1
        args = TestCommandLineCoverage()._args(policy_selection=["decision=choice"])
        monkeypatch.setattr(mod, "parse_args", lambda: args)
        monkeypatch.setattr(mod, "create_mr", lambda **_: {"status": "failed"})
        assert mod.main() == 1
        assert capsys.readouterr().err

    def test_create_mr_glab_failure_and_default_target(self, tmp_path, monkeypatch):
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        common = dict(
            rule="rule",
            components=["component"],
            effective_until="until",
            reference_url="ref",
            rhoaieng_url=None,
            rhoai_version="rhoai-3.4",
            environment="prod",
            is_self_service=False,
            policy_file="config/test/policy.yaml",
        )
        loader = type("Y", (), {"load": staticmethod(lambda _: [{"value": "rule"}])})()
        with (
            patch.object(mod, "_mutation_yaml", return_value=loader),
            patch.object(mod, "_mutation_record", return_value=[]),
            patch.object(mod, "preview_policy_mutation", return_value={"status": "confirmation_required"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
        ):
            assert mod.create_mr(**common, policy_selections={"decision": "choice"})["status"] == "stale"
        with (
            patch.object(mod, "_mutation_yaml", return_value=loader),
            patch.object(mod, "_mutation_record", return_value=[]),
            patch.object(mod, "preview_policy_mutation", return_value={"status": "applied"}),
            patch.object(mod, "apply_policy_mutation", return_value={"status": "applied"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", side_effect=[_completed(), _completed(1, stderr="glab")]),
        ):
            assert mod.create_mr(**common)["status"] == "failed"
        with (
            patch.object(mod, "get_target_file", return_value="config/test/policy.yaml"),
            patch.object(mod, "generate_exception_yaml", return_value="- value: rule\n"),
        ):
            assert (
                mod.create_mr("rule", ["component"], "until", "ref", None, "rhoai-3.4", "prod", False, dry_run=True)[
                    "status"
                ]
                == "dry_run"
            )

    def test_update_consolidated_glab_and_sync_fallback(self, tmp_path, monkeypatch):
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        specs = _version_specs()
        with (
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(stdout="")),
            patch.object(mod, "_sync_mr_description", return_value={"mr_url": "https://sync"}),
        ):
            result = mod.update_consolidated_mr(
                "branch", "rule", specs, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
            )
        assert result["mr_url"] == "https://sync"
        workdir, _policy = _repo_fixture(tmp_path / "glab")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="glab")),
        ):
            assert (
                mod.update_consolidated_mr(
                    "branch", "rule", specs, "ref", None, "prod", False, policy_file="config/test/policy.yaml"
                )["status"]
                == "failed"
            )

    def test_modernize_fork_vendor_glab_and_exception(self, tmp_path, monkeypatch):
        specs = _version_specs()
        workdir, _policy = _repo_fixture(tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
            ),
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
            patch.object(mod, "_ensure_fork", return_value="https://fork.git"),
            patch(
                "create_gitlab_mr.subprocess.run",
                side_effect=[
                    _completed(1, stderr="push"),
                    _completed(stdout="https://gitlab.example/m/-/merge_requests/8"),
                ],
            ),
        ):
            result = mod.modernize_exception_mr(
                "rule", "old", specs, "prod", vendor_tag="AMD", policy_file="config/test/policy.yaml"
            )
        assert result["status"] == "created"
        workdir, _policy = _repo_fixture(tmp_path / "glab")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_kwargs: str(workdir))
        with (
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
            ),
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
            patch("create_gitlab_mr.subprocess.run", side_effect=[_completed(), _completed(1, stderr="glab")]),
        ):
            assert (
                mod.modernize_exception_mr("rule", "old", specs, "prod", policy_file="config/test/policy.yaml")[
                    "status"
                ]
                == "failed"
            )
        workdir, _policy = _repo_fixture(tmp_path / "exception")
        monkeypatch.setattr(
            mod,
            "_run_git",
            lambda *args, **kwargs: (_ for _ in ()).throw(subprocess.CalledProcessError(1, "git", output="bad")),
        )
        assert (
            mod.modernize_exception_mr("rule", "old", specs, "prod", policy_file="config/test/policy.yaml")["status"]
            == "failed"
        )

    def test_helper_branches_and_remove_clone_mode(self, tmp_path, monkeypatch):
        mod._build_commit_message_extend("r", ["c"], "v", "u", target_file="f")
        mod._build_commit_message_extend("r", ["c"], "v", "u", exception_risk="risk")
        mod._build_commit_message_extend("r", ["c"], "v", "u", exception_remediation="fix")
        mod._build_commit_message_extend("r", ["c"], "v", "u", rhoaieng_url="e")
        mod._build_commit_message_extend("r", ["c"], "v", "u", reference_url="r")
        mod._build_commit_message_extend("r", ["c"], "v", "u", spreadsheet_url="s")
        mod._build_commit_message_remove("r", "v", "u", target_file="f")
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_FILES", raising=False)
        monkeypatch.delenv("KONFLUX_SELF_SERVICE_FILES", raising=False)
        assert mod._get_discovered_ec_files() is None and mod._get_discovered_self_service_files() is None

        workdir = tmp_path / "clone-work"
        repo = workdir / "repo"
        policy = repo / "config/test/policy.yaml"
        monkeypatch.setattr(mod, "WORK_DIR", tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(workdir))
        monkeypatch.setattr(mod, "get_target_file", lambda *args, **kwargs: "config/test/policy.yaml")

        def clone_git(cmd, **kwargs):
            if "clone" in cmd:
                policy.parent.mkdir(parents=True)
                policy.write_text("header:\n", encoding="utf-8")
            return _completed()

        with (
            patch.object(mod, "_run_git", side_effect=clone_git),
            patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "not_found", "detail": "none"}
            ),
        ):
            assert mod.remove_expired_mr("r", "u", "rhoai-3.4", "prod")["status"] == "not_found"

    def test_remove_temp_cleanup_and_fork_user_fallback(self, tmp_path, monkeypatch):
        with patch(
            "create_gitlab_mr.subprocess.run",
            side_effect=[_completed(stderr="already exists"), _completed(stderr="not logged in")],
        ):
            assert mod._ensure_fork(tmp_path) is None
        repo = tmp_path / "repo"
        policy = repo / "config/p.yaml"
        policy.parent.mkdir(parents=True)
        policy.write_text("header:\n", encoding="utf-8")
        calls = iter([_completed(), _completed(), subprocess.CalledProcessError(1, "git", output="bad")])
        with (
            patch.object(mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "ok"}),
            patch.object(
                mod,
                "_run_git",
                side_effect=lambda *a, **k: (
                    (_ for _ in ()).throw(next(calls))
                    if isinstance((value := next(iter(()), None)), subprocess.CalledProcessError)
                    else _completed()
                ),
            ),
        ):
            pass

    def test_remaining_target_branches(self, tmp_path, monkeypatch):
        mod._build_commit_message_remove("r", "v", "u")

        workdir, _policy = _repo_fixture(tmp_path / "create", target="exceptions/policy.yaml")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(workdir))
        with (
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch("create_gitlab_mr.subprocess.run", side_effect=[_completed(), _completed(1, stderr="glab")]),
        ):
            result = mod.create_mr(
                "r", ["component"], "u", "ref", None, "rhoai-3.4", "prod", True, policy_file="exceptions/policy.yaml"
            )
        assert result["status"] == "failed"

        workdir, _policy = _repo_fixture(tmp_path / "consolidated")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(workdir))
        with (
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
            patch("create_gitlab_mr.subprocess.run", side_effect=[_completed(), _completed(1, stderr="glab")]),
        ):
            assert (
                mod.create_consolidated_mr(
                    "r", _version_specs(), "ref", None, "prod", True, policy_file="config/test/policy.yaml"
                )["status"]
                == "failed"
            )

        workdir, _policy = _repo_fixture(tmp_path / "create-error")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(workdir))
        git_failure = [
            _completed(),
            _completed(),
            _completed(),
            _completed(),
            subprocess.CalledProcessError(1, "git", output="bad"),
        ]
        with (
            patch.object(mod, "_run_git", side_effect=git_failure),
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
        ):
            assert (
                mod.create_consolidated_mr(
                    "r", _version_specs(), "ref", None, "prod", False, policy_file="config/test/policy.yaml"
                )["status"]
                == "failed"
            )

        repo = tmp_path / "remove-error"
        policy = repo / "config/p.yaml"
        policy.parent.mkdir(parents=True)
        policy.write_text("header:\n", encoding="utf-8")
        git_failure = [_completed(), _completed(), subprocess.CalledProcessError(1, "git", output="bad")]
        with (
            patch.object(mod, "_run_git", side_effect=git_failure),
            patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
            ),
        ):
            assert (
                mod.remove_expired_mr("r", "u", "rhoai-3.4", "prod", clone_dir=str(repo), policy_file="config/p.yaml")[
                    "status"
                ]
                == "failed"
            )

        monkeypatch.setattr(mod, "WORK_DIR", tmp_path)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(tmp_path / "modernize-missing"))
        with (
            patch.object(mod, "get_target_file", return_value="config/test/policy.yaml"),
            patch.object(mod, "_run_git", side_effect=_run_git_success),
        ):
            assert mod.modernize_exception_mr("r", "old", _version_specs(), "prod")["status"] == "failed"

        workdir, _policy = _repo_fixture(tmp_path / "modernize-fork")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(workdir))
        with (
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
            ),
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
            patch.object(mod, "_ensure_fork", return_value=None),
            patch("create_gitlab_mr.subprocess.run", return_value=_completed(1, stderr="push")),
        ):
            assert (
                mod.modernize_exception_mr("r", "old", _version_specs(), "prod", policy_file="config/test/policy.yaml")[
                    "status"
                ]
                == "failed"
            )

        workdir, _policy = _repo_fixture(tmp_path / "modernize-references")
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(workdir))
        with (
            patch.object(mod, "_run_git", side_effect=_run_git_success),
            patch.object(
                mod, "remove_exception_from_policy_file", return_value={"action": "removed", "detail": "removed"}
            ),
            patch.object(mod, "apply_exception_to_policy_file", return_value={"action": "appended", "detail": "added"}),
            patch(
                "create_gitlab_mr.subprocess.run",
                return_value=_completed(stdout="https://gitlab.example/m/-/merge_requests/1"),
            ),
        ):
            assert (
                mod.modernize_exception_mr(
                    "r", "old", _version_specs(), "prod", reference_url="ref", policy_file="config/test/policy.yaml"
                )["status"]
                == "created"
            )

        args = TestCommandLineCoverage()._args(
            template="dev_preview", exception_risk="given-risk", exception_remediation="given-remediation"
        )
        monkeypatch.setattr(mod, "parse_args", lambda: args)
        monkeypatch.setattr(mod, "create_mr", lambda **_: {"status": "created"})
        with patch("create_jira_ticket.resolve_template", return_value={}):
            assert mod.main() == 0

        monkeypatch.setattr(
            "sys.argv",
            [
                "create_gitlab_mr.py",
                "--rule",
                "r",
                "--environment",
                "prod",
                "--reference-url",
                "ref",
                "--components",
                "c",
                "--effective-until",
                "u",
                "--rhoai-version",
                "rhoai-3.4",
                "--dry-run",
            ],
        )
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_path(mod.__file__, run_name="__main__")
        assert exc_info.value.code == 0
