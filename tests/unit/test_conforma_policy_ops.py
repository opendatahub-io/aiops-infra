"""Tests for conforma_policy_ops.py."""

from __future__ import annotations

import textwrap
import json
import runpy
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest

import conforma_policy_ops as mod


class TestResolveRepoDir:
    def test_returns_none_when_policy_dir_missing(self, tmp_path, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "stone-stg-p01.hjvn.p1")
        assert mod._resolve_repo_dir(tmp_path) is None

    def test_returns_candidate_when_policy_dir_exists(self, tmp_path, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "stone-stg-p01.hjvn.p1")
        policy_dir = tmp_path / "config" / "stone-stg-p01.hjvn.p1" / "product" / "EnterpriseContractPolicy"
        policy_dir.mkdir(parents=True)
        assert mod._resolve_repo_dir(tmp_path) == tmp_path

    def test_returns_repo_subdir_when_nested(self, tmp_path, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "stone-stg-p01.hjvn.p1")
        policy_dir = tmp_path / "repo" / "config" / "stone-stg-p01.hjvn.p1" / "product" / "EnterpriseContractPolicy"
        policy_dir.mkdir(parents=True)
        assert mod._resolve_repo_dir(tmp_path) == tmp_path / "repo"

    def test_returns_none_when_no_env_vars(self, tmp_path, monkeypatch):
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_DIR", raising=False)
        assert mod._resolve_repo_dir(tmp_path) is None


class TestRefreshClone:
    @patch("conforma_policy_ops._refresh_workdir_clone")
    def test_calls_refresh_when_repo_dir_found(self, mock_refresh, tmp_path, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "stone-stg-p01.hjvn.p1")
        (tmp_path / ".git").mkdir()
        policy_dir = tmp_path / "config" / "stone-stg-p01.hjvn.p1" / "product" / "EnterpriseContractPolicy"
        policy_dir.mkdir(parents=True)
        result = mod.refresh_clone(tmp_path)
        assert result == tmp_path
        mock_refresh.assert_called_once_with(tmp_path)

    @patch("conforma_policy_ops._refresh_workdir_clone")
    def test_returns_none_when_no_policy_dir(self, mock_refresh, tmp_path, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "stone-stg-p01.hjvn.p1")
        (tmp_path / ".git").mkdir()
        result = mod.refresh_clone(tmp_path)
        assert result is None
        mock_refresh.assert_called_once_with(tmp_path)


class TestCheckPermanentExclusions:
    def test_finds_permanent_exclusion(self):
        content = (
            "exclude:\n"
            "  - some.other.rule\n"
            "  - hermetic_task.hermetic\n"
            "  - another.rule\n"
            "volatileCriteria:\n"
            "  - value: test\n"
        )
        results: list[dict] = []
        mod._check_permanent_exclusions(content, "hermetic_task.hermetic", "rhoai-prod.yaml", results)
        assert len(results) == 1
        assert results[0]["type"] == "permanent_global_exclusion"
        assert results[0]["line"] == 3

    def test_no_match_when_rule_not_in_exclude(self):
        content = "exclude:\n  - some.other.rule\n"
        results: list[dict] = []
        mod._check_permanent_exclusions(content, "hermetic_task.hermetic", "rhoai-prod.yaml", results)
        assert len(results) == 0

    def test_ignores_comments(self):
        content = "exclude:\n  # - hermetic_task.hermetic\n  - other.rule\n"
        results: list[dict] = []
        mod._check_permanent_exclusions(content, "hermetic_task.hermetic", "rhoai-prod.yaml", results)
        assert len(results) == 0

    def test_exits_section_on_non_list_item(self):
        content = "exclude:\n  - some.rule\nvolatileCriteria:\n  - hermetic_task.hermetic\n"
        results: list[dict] = []
        mod._check_permanent_exclusions(content, "hermetic_task.hermetic", "rhoai-prod.yaml", results)
        assert len(results) == 0


class TestSearchExistingExceptions:
    @pytest.fixture(autouse=True)
    def _gitlab_env(self, monkeypatch):
        monkeypatch.setenv("GITLAB_HOST", "gitlab.test-corp.fake")
        monkeypatch.setenv("GITLAB_TOKEN", "glpat-test-only")

    def test_returns_not_checked_when_no_dir(self, tmp_path):
        result = mod.search_existing_exceptions(
            "hermetic_task.hermetic", ["registry-rhoai-prod.yaml"], str(tmp_path / "nonexistent")
        )
        assert result["checked"] is False

    def test_returns_not_checked_when_no_env_vars(self, tmp_path, monkeypatch):
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_DIR", raising=False)
        result = mod.search_existing_exceptions("hermetic_task.hermetic", ["registry-rhoai-prod.yaml"], str(tmp_path))
        assert result["checked"] is False
        assert "KONFLUX_CLUSTER_DOMAIN" in result["reason"]

    def test_finds_permanent_exclusion_in_policy_file(self, tmp_path, monkeypatch):
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        policy_dir = tmp_path / "policy"
        policy_dir.mkdir()
        policy_file = policy_dir / "registry-rhoai-prod.yaml"
        policy_file.write_text("exclude:\n  - hermetic_task.hermetic\n")

        result = mod.search_existing_exceptions("hermetic_task.hermetic", ["registry-rhoai-prod.yaml"], str(tmp_path))
        assert result["checked"] is True
        assert result["permanent_count"] == 1

    def test_finds_volatile_exceptions_in_policy_file(self, tmp_path, monkeypatch):
        """Volatile (volatileCriteria) exceptions must be found, not just permanent ones.

        Regression guard: the import of _find_existing_exceptions from
        create_gitlab_mr must succeed, otherwise volatile exceptions are
        silently invisible and coverage reports are wrong.
        """
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        policy_dir = tmp_path / "policy"
        policy_dir.mkdir()
        policy_file = policy_dir / "registry-rhoai-prod.yaml"
        policy_file.write_text(
            "volatileCriteria:\n"
            "          - value: rpm_signature.allowed:abc123\n"
            "            componentNames:\n"
            "              - odh-foo-v3-5-ea-1\n"
            '            effectiveUntil: "2099-01-01T00:00:00Z"\n'
            "            reference: https://issues.redhat.com/browse/TEST-1\n"
        )

        result = mod.search_existing_exceptions(
            "rpm_signature.allowed:abc123", ["registry-rhoai-prod.yaml"], str(tmp_path)
        )
        assert result["checked"] is True
        assert result["count"] >= 1, (
            "Volatile exceptions not found — _find_existing_exceptions import from create_gitlab_mr is likely broken"
        )
        exc = result["existing_exceptions"][0]
        assert exc["componentNames"] == ["odh-foo-v3-5-ea-1"]
        assert "2099" in exc["effectiveUntil"]
        assert "block_start_line" in exc
        assert isinstance(exc["block_start_line"], int)
        assert exc["block_start_line"] >= 1

    def test_finds_suffixed_exception_when_query_uses_base_rule(self, tmp_path, monkeypatch):
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        policy_dir = tmp_path / "policy"
        policy_dir.mkdir()
        policy_file = policy_dir / "registry-rhoai-prod.yaml"
        policy_file.write_text(
            "volatileConfig:\n"
            "          - value: rpm_signature.allowed:05b555b38483c65d\n"
            "            componentNames:\n"
            "              - odh-openvino-model-server-v3-6-ea-1\n"
            '            effectiveUntil: "2099-01-01T00:00:00Z"\n'
        )

        result = mod.search_existing_exceptions("rpm_signature.allowed", ["registry-rhoai-prod.yaml"], str(tmp_path))

        assert result["checked"] is True
        assert result["count"] == 1
        assert result["existing_exceptions"][0]["componentNames"] == ["odh-openvino-model-server-v3-6-ea-1"]


class TestNormalizedExceptionMatcher:
    def test_matches_current_structured_policy_and_preserves_arguments(self):
        content = textwrap.dedent(
            '''
            spec:
              sources:
                - volatileConfig:
                    exclude:
                      - value: "base_image_registries.base_image_permitted:registry.stage.redhat.io/rhai/modelcar-redhatai-all-minilm-l6-v2"
                        componentNames:
                          - odh-trustyai-nemo-guardrails-server-v3-6-ea-1
                        effectiveUntil: "2026-09-30T00:00:00Z"
                        reference: https://issues.redhat.com/browse/TEST-1
            '''
        )

        result = mod.find_existing_exceptions(
            content,
            "base_image_registries.base_image_permitted",
            source_file="config/example.yaml",
        )

        assert len(result) == 1
        assert result[0]["value"].endswith("all-minilm-l6-v2")
        assert result[0]["base_rule"] == "base_image_registries.base_image_permitted"
        assert result[0]["extra_argument"].endswith("all-minilm-l6-v2")
        assert result[0]["component_names"] == ["odh-trustyai-nemo-guardrails-server-v3-6-ea-1"]
        assert result[0]["source_file"] == "config/example.yaml"
        assert result[0]["source_kind"] == "volatile_config_exclude"

    def test_matches_all_observed_nemo_guardrails_parameterized_values(self):
        values = [
            "registry.stage.redhat.io/rhai/modelcar-redhatai-all-minilm-l6-v2",
            "registry.stage.redhat.io/rhai/modelcar-redhatai-en-core-web-lg",
            "registry.stage.redhat.io/rhai/modelcar-redhatai-nltk-punkt-tab",
            "registry.stage.redhat.io/rhai/modelcar-redhatai-snowflake-arctic-embed-m-long",
        ]
        content = "\n".join(
            [
                "spec:",
                "  sources:",
                "    - volatileConfig:",
                "        exclude:",
                *[
                    f"          - value: 'base_image_registries.base_image_permitted:{value}'"
                    for value in values
                ],
            ]
        )

        result = mod.find_existing_exceptions(content, "base_image_registries.base_image_permitted")

        assert [entry["extra_argument"] for entry in result] == values

    def test_exact_parameterized_query_does_not_match_other_suffix(self):
        content = textwrap.dedent(
            """
            spec:
              configuration:
                volatileCriteria:
                  - value: 'rpm_signature.allowed:abc123'
                  - value: "rpm_signature.allowed:def456"
                  - value: rpm_signature.allowed-extra:abc123
            """
        )

        exact = mod.find_existing_exceptions(content, "rpm_signature.allowed:abc123")
        base = mod.find_existing_exceptions(content, "rpm_signature.allowed")

        assert [entry["value"] for entry in exact] == ["rpm_signature.allowed:abc123"]
        assert [entry["value"] for entry in base] == [
            "rpm_signature.allowed:abc123",
            "rpm_signature.allowed:def456",
        ]

    def test_preserves_long_suffix_after_first_colon(self):
        value = "rpm_signature.allowed:https://registry.example/path?x=1&y=2:sha256:abc"
        content = textwrap.dedent(
            f"""
            spec:
              configuration:
                volatileCriteria:
                  - value: "{value}"
            """
        )

        result = mod.find_existing_exceptions(content, "rpm_signature.allowed")

        assert result[0]["extra_argument"] == value.split(":", 1)[1]

    def test_does_not_match_similar_base_rule(self):
        content = "spec:\n  configuration:\n    volatileCriteria:\n      - value: rpm_signature.allowed-extra:abc123\n"

        assert mod.find_existing_exceptions(content, "rpm_signature.allowed") == []

    def test_reports_malformed_yaml(self):
        with pytest.raises(ValueError, match="Could not parse policy YAML"):
            mod.find_existing_exceptions("spec: [", "some.rule")

    def test_excludes_files_not_in_policy_files(self, tmp_path, monkeypatch):
        """Files not listed in policy_files must be skipped entirely.

        Regression guard for cross-product contamination: an unscoped exception
        in a desktop-extensions policy file must NOT appear in RHOAI results.
        """
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        policy_dir = tmp_path / "policy"
        policy_dir.mkdir()

        rhoai_file = policy_dir / "registry-rhoai-prod.yaml"
        rhoai_file.write_text("exclude:\n  - hermetic_task.hermetic\n")

        other_file = policy_dir / "registry-red-hat-desktop-extensions-prod.yaml"
        other_file.write_text("exclude:\n  - hermetic_task.hermetic\n")

        result = mod.search_existing_exceptions("hermetic_task.hermetic", ["registry-rhoai-prod.yaml"], str(tmp_path))
        assert result["checked"] is True
        assert result["permanent_count"] == 1
        assert result["permanent_exclusions"][0]["file"].endswith("registry-rhoai-prod.yaml")

    def test_no_results_when_policy_files_exclude_all(self, tmp_path, monkeypatch):
        """When policy_files doesn't match any existing file, nothing is found."""
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        policy_dir = tmp_path / "policy"
        policy_dir.mkdir()

        other_file = policy_dir / "registry-red-hat-desktop-extensions-prod.yaml"
        other_file.write_text("exclude:\n  - hermetic_task.hermetic\n")

        result = mod.search_existing_exceptions("hermetic_task.hermetic", ["registry-rhoai-prod.yaml"], str(tmp_path))
        assert result["checked"] is True
        assert result["permanent_count"] == 0
        assert result["count"] == 0


class TestSelfServiceRuleMatches:
    def test_exact_match(self):
        assert mod._self_service_rule_matches("schedule.weekday_restriction", "schedule.weekday_restriction") is True

    def test_subcode_match(self):
        assert (
            mod._self_service_rule_matches(
                "test.no_failed_tests:fbc-target-index-pruning-check",
                "test.no_failed_tests",
            )
            is True
        )

    def test_reverse_subcode_match(self):
        assert (
            mod._self_service_rule_matches(
                "test.no_failed_tests",
                "test.no_failed_tests:fbc-target-index-pruning-check",
            )
            is True
        )

    def test_no_match(self):
        assert mod._self_service_rule_matches("schedule.weekday_restriction", "hermetic_task.hermetic") is False

    def test_partial_name_no_match(self):
        assert mod._self_service_rule_matches("test.no_failed", "test.no_failed_tests") is False


class TestBuildDigestToComponentMap:
    def test_builds_map_from_csv(self, tmp_path):
        csv_content = textwrap.dedent("""\
            type,component_name,image,code
            violation,odh-dashboard-v3-5-ea-2,quay.io/rhoai/odh-dashboard-rhel9@sha256:abc123,test.rule
            violation,rhoai-fbc-fragment-v3-5,quay.io/rhoai/rhoai-fbc-fragment@sha256:def456,test.rule
        """)
        csv_file = tmp_path / "report.csv"
        csv_file.write_text(csv_content)

        result = mod._build_digest_to_component_map(str(csv_file))
        assert result["sha256:abc123"] == "odh-dashboard-v3-5-ea-2"
        assert result["sha256:def456"] == "rhoai-fbc-fragment-v3-5"

    def test_handles_image_without_digest(self, tmp_path):
        csv_content = textwrap.dedent("""\
            type,component_name,image,code
            violation,comp1,quay.io/repo/image:tag,test.rule
        """)
        csv_file = tmp_path / "report.csv"
        csv_file.write_text(csv_content)

        result = mod._build_digest_to_component_map(str(csv_file))
        assert len(result) == 0


class TestSearchSelfServiceExceptions:
    def test_finds_rule_in_flat_yaml(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()
        (exc_dir / "registry-rhoai-stage.yaml").write_text(
            textwrap.dedent("""\
            ---
            - value: schedule.weekday_restriction
              imageRef: sha256:ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff
        """)
        )

        result = mod.search_self_service_exceptions(
            "schedule.weekday_restriction",
            ["registry-rhoai-stage.yaml"],
            clone_dir=str(tmp_path),
        )
        assert result["checked"] is True
        assert len(result["matching_entries"]) == 1
        assert result["matching_entries"][0]["value"] == "schedule.weekday_restriction"
        assert "exceptions/registry-rhoai-stage.yaml" in result["source_files"]

    def test_matches_subcode_rule(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()
        (exc_dir / "fbc-rhoai-stage.yaml").write_text(
            textwrap.dedent("""\
            ---
            - value: test.no_failed_tests:fbc-target-index-pruning-check
              imageRef: sha256:abc123
        """)
        )

        result = mod.search_self_service_exceptions(
            "test.no_failed_tests",
            ["fbc-rhoai-stage.yaml"],
            clone_dir=str(tmp_path),
        )
        assert result["checked"] is True
        assert len(result["matching_entries"]) >= 1

    def test_returns_empty_when_rule_not_present(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()
        (exc_dir / "registry-rhoai-stage.yaml").write_text(
            textwrap.dedent("""\
            ---
            - value: schedule.weekday_restriction
              imageRef: sha256:fff
        """)
        )

        result = mod.search_self_service_exceptions(
            "hermetic_task.hermetic",
            ["registry-rhoai-stage.yaml"],
            clone_dir=str(tmp_path),
        )
        assert result["checked"] is True
        assert len(result["matching_entries"]) == 0
        assert len(result["covered_components"]) == 0

    def test_handles_missing_exception_file(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()

        result = mod.search_self_service_exceptions(
            "test.rule",
            ["nonexistent-file.yaml"],
            clone_dir=str(tmp_path),
        )
        assert result["checked"] is True
        assert len(result["matching_entries"]) == 0

    def test_handles_missing_exceptions_dir(self, tmp_path):
        result = mod.search_self_service_exceptions(
            "test.rule",
            ["some-file.yaml"],
            clone_dir=str(tmp_path),
        )
        assert result["checked"] is False

    def test_cross_references_imageref_with_csv(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()
        (exc_dir / "fbc-rhoai-prod.yaml").write_text(
            textwrap.dedent("""\
            ---
            - value: test.no_failed_tests:fbc-target-index-pruning-check
              imageRef: sha256:abc123
            - value: test.no_failed_tests:fbc-target-index-pruning-check
              imageRef: sha256:def456
        """)
        )

        csv_content = textwrap.dedent("""\
            type,component_name,image,code
            violation,rhoai-fbc-fragment-v3-5,quay.io/rhoai/fbc@sha256:abc123,test.no_failed_tests
            violation,other-component-v3-5,quay.io/rhoai/other@sha256:ghi789,test.no_failed_tests
        """)
        csv_file = tmp_path / "report.csv"
        csv_file.write_text(csv_content)

        result = mod.search_self_service_exceptions(
            "test.no_failed_tests",
            ["fbc-rhoai-prod.yaml"],
            clone_dir=str(tmp_path),
            csv_path=str(csv_file),
        )
        assert result["checked"] is True
        assert "rhoai-fbc-fragment-v3-5" in result["covered_components"]
        assert "other-component-v3-5" not in result["covered_components"]

    def test_respects_component_names_scoping(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()
        (exc_dir / "registry-rhoai-stage.yaml").write_text(
            textwrap.dedent("""\
            ---
            - value: hermetic_task.hermetic
              componentNames:
                - odh-dashboard-v3-5-ea-2
                - odh-notebook-v3-5-ea-2
              effectiveUntil: "2099-01-01T00:00:00Z"
        """)
        )

        result = mod.search_self_service_exceptions(
            "hermetic_task.hermetic",
            ["registry-rhoai-stage.yaml"],
            clone_dir=str(tmp_path),
        )
        assert result["checked"] is True
        assert "odh-dashboard-v3-5-ea-2" in result["covered_components"]
        assert "odh-notebook-v3-5-ea-2" in result["covered_components"]

    def test_excludes_expired_entries(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()
        (exc_dir / "registry-rhoai-stage.yaml").write_text(
            textwrap.dedent("""\
            ---
            - value: hermetic_task.hermetic
              effectiveUntil: "2020-01-01T00:00:00Z"
        """)
        )

        result = mod.search_self_service_exceptions(
            "hermetic_task.hermetic",
            ["registry-rhoai-stage.yaml"],
            clone_dir=str(tmp_path),
        )
        assert result["checked"] is True
        assert len(result["matching_entries"]) == 0

    def test_unscoped_entry_marks_has_unscoped(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()
        (exc_dir / "registry-rhoai-stage.yaml").write_text(
            textwrap.dedent("""\
            ---
            - value: schedule.weekday_restriction
        """)
        )

        result = mod.search_self_service_exceptions(
            "schedule.weekday_restriction",
            ["registry-rhoai-stage.yaml"],
            clone_dir=str(tmp_path),
        )
        assert result["checked"] is True
        assert result["has_unscoped"] is True


class TestPolicyHelpers:
    def test_refresh_workdir_clone_fetches_and_resets(self, tmp_path):
        run_git = MagicMock()
        with patch.dict(sys.modules, {"gitlab_ops": __import__("types").SimpleNamespace(run_git=run_git)}):
            mod._refresh_workdir_clone(tmp_path)
            assert run_git.call_args_list[0].args[0] == ["git", "fetch", "origin", "main"]
            assert run_git.call_args_list[1].args[0] == ["git", "reset", "--hard", "origin/main"]

    def test_refresh_clone_clones_and_removes_existing_target(self, tmp_path, monkeypatch):
        target = tmp_path / "nested" / "clone"
        target.mkdir(parents=True)
        (target / "stale.txt").write_text("stale")
        fake_gitlab = __import__("types").SimpleNamespace(
            authenticated_clone_url=lambda project: f"https://example/{project}.git",
            run_git=MagicMock(),
        )
        monkeypatch.setenv("GITLAB_PROJECT", "group/project")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        with patch.dict(sys.modules, {"gitlab_ops": fake_gitlab}):
            result = mod.refresh_clone(target)
        assert result is None
        fake_gitlab.run_git.assert_called_once_with(
            ["git", "clone", "--depth=1", "--branch", "main", "https://example/group/project.git", str(target)],
            timeout=120,
        )
        assert not (target / "stale.txt").exists()

    def test_refresh_clone_clones_into_missing_target(self, tmp_path, monkeypatch):
        target = tmp_path / "missing" / "clone"
        fake_gitlab = __import__("types").SimpleNamespace(
            authenticated_clone_url=lambda project: "https://example/repo.git", run_git=MagicMock()
        )
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        with patch.dict(sys.modules, {"gitlab_ops": fake_gitlab}):
            assert mod.refresh_clone(target) is None
        assert fake_gitlab.run_git.called

    def test_yaml_and_matching_helpers_cover_scalars_and_suffixes(self):
        assert mod._yaml_plain({"a": [1, {"b": 2}]}) == {"a": [1, {"b": 2}]}
        assert mod._yaml_plain("plain") == "plain"
        assert mod.exception_value_matches("rule:suffix", "rule")
        assert not mod.exception_value_matches("rule:suffix", "rule:other")
        assert mod.exception_value_covers("rule", "rule:suffix")
        assert not mod.exception_value_covers("rule:suffix", "rule:other")

    def test_iter_sequences_ignores_non_mapping_and_nested_non_mapping_values(self):
        assert list(mod._iter_exception_sequences([])) == []
        assert list(mod._iter_exception_sequences({"volatileCriteria": "wrong", "volatileConfig": {}, "x": ["wrong"]})) == []

    def test_node_metadata_fallbacks(self):
        assert mod._node_line(object(), 7) == 7
        assert mod._node_end_line(object(), 7) == 8
        assert mod._mapping_key_line({}, "missing") is None

        class Location:
            line = 3
            end_line = 6

        class Node:
            lc = Location()

        assert mod._node_end_line(Node(), 3) == 6

    def test_find_exceptions_handles_empty_root_non_mapping_entries_and_missing_rule(self):
        assert mod.find_existing_exceptions("") == []
        with pytest.raises(ValueError, match="root must be a mapping"):
            mod.find_existing_exceptions("- item")
        content = "volatileCriteria:\n  - not-a-mapping\n  - other: value\n"
        assert mod.find_existing_exceptions(content, "rule") == []

    def test_digest_map_skips_missing_fields(self, tmp_path):
        csv_file = tmp_path / "report.csv"
        csv_file.write_text("image,component_name\n,component\nimage@sha256:x,\n")
        assert mod._build_digest_to_component_map(str(csv_file)) == {}


class TestSearchSelfServiceEdgeCases:
    def test_skips_invalid_yaml_and_non_list_documents(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()
        (exc_dir / "bad.yaml").write_text("[invalid")
        (exc_dir / "mapping.yaml").write_text("value: rule\n")
        result = mod.search_self_service_exceptions("rule", ["bad.yaml", "mapping.yaml"], str(tmp_path))
        assert result["matching_entries"] == []

    def test_skips_non_mapping_entries_and_invalid_or_future_dates(self, tmp_path):
        exc_dir = tmp_path / "exceptions"
        exc_dir.mkdir()
        (exc_dir / "entries.yaml").write_text(
            "- scalar\n"
            "- value: rule\n  effectiveUntil: not-a-date\n"
            "- value: rule\n  effectiveUntil: '2099-01-01T00:00:00Z'\n  componentNames: []\n"
        )
        result = mod.search_self_service_exceptions("rule", ["entries.yaml"], str(tmp_path))
        assert len(result["matching_entries"]) == 2
        assert result["has_unscoped"] is True


class TestSearchExistingExceptionEdges:
    def test_uses_workdir_when_clone_is_omitted_and_reports_missing_policy(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mod, "WORK_DIR", tmp_path)
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "missing")
        result = mod.search_existing_exceptions("rule", ["policy.yaml"])
        assert result["checked"] is False
        assert "Policy dir not found" in result["reason"]

    def test_ignores_policy_files_without_the_requested_rule(self, tmp_path, monkeypatch):
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        policy_dir = tmp_path / "policy"
        policy_dir.mkdir()
        (policy_dir / "policy.yaml").write_text("volatileCriteria:\n  - value: other.value\n")
        result = mod.search_existing_exceptions("rule", ["policy.yaml"], str(tmp_path))
        assert result["checked"] is True
        assert result["count"] == 0

    def test_checks_permanent_exclusions_when_rule_is_present(self, tmp_path, monkeypatch):
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        policy_dir = tmp_path / "policy"
        policy_dir.mkdir()
        (policy_dir / "policy.yaml").write_text("exclude:\n  - rule\n")
        result = mod.search_existing_exceptions("rule", ["policy.yaml"], str(tmp_path))
        assert result["permanent_count"] == 1


def _gate_result(**overrides):
    result = {"checked": True, "existing_exceptions": [], "permanent_exclusions": [], "count": 0}
    result.update(overrides)
    return result


class TestExistingExceptionGate:
    def _call(self, monkeypatch, existing, **kwargs):
        monkeypatch.setattr(mod, "_resolve_repo_dir", lambda _: __import__("pathlib").Path("/repo"))
        monkeypatch.setattr(mod, "search_existing_exceptions", lambda *args: existing)
        monkeypatch.setattr(mod.conforma_mr_ops, "search_open_exception_mrs", lambda rule: [])
        return mod.check_existing_exception_gate(
            "rule", ["component-a", "component-b"], ["registry-rhoai-prod.yaml"], "prod",
            clone_dir="/repo", skip_refresh=True, **kwargs
        )

    def test_clone_refresh_failure_is_error(self, tmp_path, monkeypatch):
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        policy = tmp_path / "policy"
        policy.mkdir()
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "policy")
        monkeypatch.setattr(mod, "_refresh_workdir_clone", MagicMock(side_effect=subprocess.CalledProcessError(1, "git")))
        result = mod.check_existing_exception_gate(
            "rule", ["component-a"], ["registry-rhoai-prod.yaml"], "prod", clone_dir=str(tmp_path)
        )
        assert result["status"] == "error"
        assert "Refusing to use stale data" in result["reason"]

    def test_clone_failure_is_error(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "_resolve_repo_dir", lambda _: None)
        fake_gitlab = __import__("types").SimpleNamespace(authenticated_clone_url=MagicMock(side_effect=RuntimeError("offline")))
        with patch.dict(sys.modules, {"gitlab_ops": fake_gitlab}):
            result = mod.check_existing_exception_gate(
                "rule", ["component-a"], ["registry-rhoai-prod.yaml"], "prod", clone_dir=str(tmp_path)
            )
        assert result["status"] == "error"
        assert "Could not clone" in result["reason"]

    def test_search_failure_is_error(self, monkeypatch):
        result = self._call(monkeypatch, {"checked": False, "reason": "missing policy"})
        assert result["status"] == "error"
        assert "missing policy" in result["reason"]

    def test_permanent_status(self, monkeypatch):
        result = self._call(
            monkeypatch,
            _gate_result(
                permanent_exclusions=[{"file": "registry-rhoai-prod.yaml", "line": 4}],
            ),
        )
        assert result["status"] == "permanent"
        assert len(result["exception_matches"]) == 2

    def test_no_existing_exceptions_passes(self, monkeypatch):
        result = self._call(monkeypatch, _gate_result())
        assert result["status"] == "passed"

    def test_open_merge_requests_are_enriched(self, monkeypatch):
        mr = {"iid": 7, "description": "details", "title": "exception"}
        monkeypatch.setattr(mod, "_resolve_repo_dir", lambda _: __import__("pathlib").Path("/repo"))
        monkeypatch.setattr(mod, "search_existing_exceptions", lambda *args: _gate_result())
        monkeypatch.setattr(mod.conforma_mr_ops, "analyze_mr_component_coverage", lambda **kwargs: {"covered": True})
        result = mod.check_existing_exception_gate(
            "rule", ["component-a"], ["registry-rhoai-prod.yaml"], "prod", clone_dir="/repo",
            prefetched_mrs=[mr], skip_refresh=True
        )
        assert result["open_merge_requests"] == [{"iid": 7, "title": "exception", "covered": True}]

    def test_blocked_by_component_exception(self, monkeypatch):
        exception = {
            "file": "registry-rhoai-prod.yaml", "block_start_line": 9, "componentNames": ["component-a", "component-b"],
            "has_componentNames": True, "effectiveUntil": "2099-01-01T00:00:00Z", "exception_value": "rule",
        }
        result = self._call(monkeypatch, _gate_result(existing_exceptions=[exception], count=1))
        assert result["status"] == "blocked"
        assert result["covered_components"] == ["component-a", "component-b"]

    def test_partial_and_image_url_coverage(self, monkeypatch):
        exceptions = [
            {"file": "registry-rhoai-prod.yaml", "has_componentNames": False, "imageUrl": "quay.io/org/component-a:tag", "effectiveUntil": "2099-01-01T00:00:00Z", "exception_value": "rule"},
            {"file": "registry-rhoai-prod.yaml", "has_componentNames": False, "imageUrl": "quay.io/org/other:tag", "effectiveUntil": "2099-01-01T00:00:00Z", "exception_value": "rule"},
        ]
        monkeypatch.setattr(mod.conforma_mr_ops, "image_url_covers_component", lambda image, component: component == "component-a")
        result = self._call(monkeypatch, _gate_result(existing_exceptions=exceptions, count=2))
        assert result["status"] == "partial"
        assert result["covered_components"] == ["component-a"]

    def test_unscoped_exception_covers_all_and_duplicate_is_ignored(self, monkeypatch):
        exception = {
            "file": "registry-rhoai-prod.yaml", "has_componentNames": False, "imageUrl": "", "effectiveUntil": None,
            "exception_value": "rule", "entry_fingerprint": "same",
        }
        result = self._call(monkeypatch, _gate_result(existing_exceptions=[exception, exception], count=2))
        assert result["status"] == "blocked"
        assert len(result["active_exceptions"]) == 1

    def test_expired_wrong_environment_and_unparseable_entries_are_handled(self, monkeypatch):
        exceptions = [
            {"file": "registry-rhoai-prod.yaml", "componentNames": ["component-a"], "has_componentNames": True, "effectiveUntil": "2020-01-01T00:00:00Z"},
            {"file": "registry-rhoai-stage.yaml", "componentNames": ["component-a"], "has_componentNames": True, "effectiveUntil": "2099-01-01T00:00:00Z"},
            {"file": "registry-rhoai-prod.yaml", "componentNames": ["component-a"], "has_componentNames": True, "effectiveUntil": "not-a-date", "exception_value": "rule"},
        ]
        result = self._call(monkeypatch, _gate_result(existing_exceptions=exceptions, count=3))
        assert result["status"] == "partial"

    def test_aliases_expand_component_names(self, monkeypatch):
        exception = {
            "file": "registry-rhoai-prod.yaml", "componentNames": ["old-name"], "has_componentNames": True,
            "effectiveUntil": "2099-01-01T00:00:00Z", "exception_value": "rule",
        }
        result = self._call(monkeypatch, _gate_result(existing_exceptions=[exception], count=1), aliases={"old-name": {"component-a"}})
        assert result["status"] == "partial"

    def test_ignores_unlisted_file_and_unmatched_image_exception(self, monkeypatch):
        exceptions = [
            {"file": "registry-rhoai-prod-other.yaml", "has_componentNames": False, "imageUrl": "img", "effectiveUntil": None},
            {"file": "registry-rhoai-prod.yaml", "has_componentNames": True, "componentNames": ["other"], "effectiveUntil": None},
            {"file": "registry-rhoai-prod.yaml", "has_componentNames": False, "imageUrl": "img", "effectiveUntil": None},
            {"file": "registry-rhoai-prod.yaml", "has_componentNames": True, "componentNames": [], "effectiveUntil": None},
            {"file": "registry-rhoai-prod.yaml", "has_componentNames": False, "imageUrl": "img", "effectiveUntil": None},
        ]
        monkeypatch.setattr(mod.conforma_mr_ops, "image_url_covers_component", lambda *_: False)
        result = self._call(monkeypatch, _gate_result(existing_exceptions=exceptions, count=3))
        assert result["status"] == "passed"

    def test_all_existing_exceptions_expired_passes(self, monkeypatch):
        exception = {
            "file": "registry-rhoai-prod.yaml", "has_componentNames": True, "componentNames": ["component-a"],
            "effectiveUntil": "2020-01-01T00:00:00Z",
        }
        result = self._call(monkeypatch, _gate_result(existing_exceptions=[exception], count=1))
        assert result["status"] == "passed"

    def test_clone_refreshes_existing_target_when_repo_resolution_fails(self, monkeypatch, tmp_path):
        target = tmp_path / "clone"
        (target / ".git").mkdir(parents=True)
        monkeypatch.setattr(mod, "_resolve_repo_dir", lambda _: None)
        monkeypatch.setattr(mod, "_refresh_workdir_clone", MagicMock())
        monkeypatch.setattr(mod, "search_existing_exceptions", lambda *args: _gate_result())
        monkeypatch.setattr(mod.conforma_mr_ops, "search_open_exception_mrs", lambda rule: [])
        result = mod.check_existing_exception_gate("rule", ["component-a"], ["policy.yaml"], "prod", clone_dir=str(target))
        assert result["status"] == "passed"

    def test_clones_when_no_clone_dir_is_supplied(self, monkeypatch, tmp_path):
        fake_gitlab = __import__("types").SimpleNamespace(
            authenticated_clone_url=lambda project: "https://example/repo.git", run_git=MagicMock()
        )
        monkeypatch.setattr(mod, "WORK_DIR", tmp_path)
        monkeypatch.setattr(mod, "search_existing_exceptions", lambda *args: _gate_result())
        monkeypatch.setattr(mod.conforma_mr_ops, "search_open_exception_mrs", lambda rule: [])
        with patch.dict(sys.modules, {"gitlab_ops": fake_gitlab}):
            result = mod.check_existing_exception_gate("rule", ["component-a"], ["policy.yaml"], "prod")
        assert result["status"] == "passed"

    def test_removes_existing_non_git_target_before_clone(self, monkeypatch, tmp_path):
        target = tmp_path / "clone"
        target.mkdir()
        (target / "stale").write_text("old")
        fake_gitlab = __import__("types").SimpleNamespace(
            authenticated_clone_url=lambda project: "https://example/repo.git", run_git=MagicMock()
        )
        monkeypatch.setattr(mod, "_resolve_repo_dir", lambda _: None)
        monkeypatch.setattr(mod, "search_existing_exceptions", lambda *args: _gate_result())
        monkeypatch.setattr(mod.conforma_mr_ops, "search_open_exception_mrs", lambda rule: [])
        with patch.dict(sys.modules, {"gitlab_ops": fake_gitlab}):
            result = mod.check_existing_exception_gate("rule", ["component-a"], ["policy.yaml"], "prod", clone_dir=str(target))
        assert result["status"] == "passed"
        assert not (target / "stale").exists()


class TestMain:
    def test_search_command_refresh_failure_returns_one(self, monkeypatch, capsys, tmp_path):
        monkeypatch.setattr(sys, "argv", ["policy", "search-exceptions", "--rule", "rule", "--policy-files", "a.yaml", "--clone-dir", str(tmp_path)])
        monkeypatch.setattr(mod, "_refresh_workdir_clone", MagicMock(side_effect=subprocess.TimeoutExpired("git", 1)))
        assert mod.main() == 1
        assert "remote unreachable" in capsys.readouterr().out

    def test_search_command_prints_result(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["policy", "search-exceptions", "--rule", "rule", "--policy-files", "a.yaml"])
        monkeypatch.setattr(mod, "search_existing_exceptions", lambda rule, files, clone: {"checked": True})
        assert mod.main() == 0
        assert json.loads(capsys.readouterr().out) == {"checked": True}

    def test_gate_command_returns_one_only_when_blocked(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["policy", "check-gate", "--rule", "rule", "--components", "a,b", "--policy-files", "p.yaml", "--environment", "prod"])
        monkeypatch.setattr(mod, "check_existing_exception_gate", lambda **kwargs: {"status": "blocked"})
        assert mod.main() == 1
        assert json.loads(capsys.readouterr().out)["status"] == "blocked"

    def test_main_prints_help_for_unknown_command_namespace(self, monkeypatch):
        monkeypatch.setattr(mod.argparse.ArgumentParser, "parse_args", lambda self: __import__("types").SimpleNamespace(command="unknown"))
        assert mod.main() == 1

    def test_module_entrypoint_executes_main(self, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["policy", "--help"])
        with pytest.raises(SystemExit) as error:
            runpy.run_path(mod.__file__, run_name="__main__")
        assert error.value.code == 0
