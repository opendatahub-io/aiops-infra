"""Tests for manage_exceptions.py -- fuzzy matching and exception search."""

from __future__ import annotations

import subprocess
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

import pytest
import yaml

import conforma_context_ops
import manage_exceptions as mod
from exception_scanner import search_exceptions_for_components
from exception_scanner import scan_self_service_exceptions
from exception_scanner import scan_permanent_exclusions
from exception_scanner import fuzzy_component_match
from exception_scanner import strip_version_suffix
from exception_scanner import extract_image_base
from exception_scanner import fuzzy_image_match
from exception_scanner import normalize_name
import exception_scanner


def _args(**overrides):
    values = {
        "clone_dir": None,
        "environment": "prod",
        "violations_input": None,
        "output": None,
        "components": ["mlflow"],
        "no_refresh": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _exception(**overrides):
    value = {
        "rule": "rule.one",
        "has_component_names": True,
        "component_names": ["component-a", "component-b"],
        "is_unscoped": False,
        "is_expired": True,
    }
    value.update(overrides)
    return value


# ---------------------------------------------------------------------------
# _normalize_name
# ---------------------------------------------------------------------------


class TestNormalizeName:
    def test_strips_hyphens(self):
        assert normalize_name("nemo-guardrails") == "nemoguardrails"

    def test_strips_underscores(self):
        assert normalize_name("nemo_guardrails") == "nemoguardrails"

    def test_mixed_separators(self):
        assert normalize_name("odh-nemo_guard-rails") == "odhnemoguardrails"

    def test_already_clean(self):
        assert normalize_name("mlflow") == "mlflow"

    def test_uppercased(self):
        assert normalize_name("ODH-Dashboard") == "odhdashboard"


# ---------------------------------------------------------------------------
# _strip_version_suffix
# ---------------------------------------------------------------------------


class TestStripVersionSuffix:
    def test_simple_version(self):
        assert strip_version_suffix("odh-dashboard-v3-4") == "odh-dashboard"

    def test_ea_version(self):
        assert strip_version_suffix("odh-vllm-v3-5-ea-1") == "odh-vllm"

    def test_no_version(self):
        assert strip_version_suffix("odh-dashboard") == "odh-dashboard"

    def test_bare_name(self):
        assert strip_version_suffix("mlflow") == "mlflow"


# ---------------------------------------------------------------------------
# _extract_image_base
# ---------------------------------------------------------------------------


class TestExtractImageBase:
    def test_strips_rhel_suffix(self):
        assert extract_image_base("quay.io/rhoai/odh-dashboard-rhel9") == "odh-dashboard"

    def test_strips_ubi_suffix(self):
        assert extract_image_base("quay.io/rhoai/odh-vllm-ubi8") == "odh-vllm"

    def test_no_suffix(self):
        assert extract_image_base("quay.io/rhoai/odh-mlflow") == "odh-mlflow"

    def test_bare_name(self):
        assert extract_image_base("odh-dashboard-rhel9") == "odh-dashboard"


# ---------------------------------------------------------------------------
# _fuzzy_component_match
# ---------------------------------------------------------------------------


class TestFuzzyComponentMatch:
    def test_exact_match(self):
        assert fuzzy_component_match("odh-mlflow", "odh-mlflow")

    def test_hyphen_vs_underscore(self):
        assert fuzzy_component_match("nemo-guardrails", "odh-nemo_guardrails-v3-5-ea-1")

    def test_no_separator(self):
        assert fuzzy_component_match("nemoguardrails", "odh-nemo-guardrails-v3-4")

    def test_with_version_suffix(self):
        assert fuzzy_component_match("mlflow", "odh-mlflow-v3-3")

    def test_with_odh_prefix(self):
        assert fuzzy_component_match("mlflow", "odh-mlflow-v3-3")

    def test_with_rhoai_prefix(self):
        assert fuzzy_component_match("dashboard", "rhoai-dashboard-v3-4")

    def test_non_match(self):
        assert not fuzzy_component_match("vllm", "odh-mlflow-v3-3")

    def test_partial_substring(self):
        assert fuzzy_component_match("mlmd", "odh-mlmd-grpc-server-v2-25")

    def test_search_term_with_version(self):
        assert fuzzy_component_match("odh-mlflow-v3-3", "odh-mlflow-v3-3")


# ---------------------------------------------------------------------------
# _fuzzy_image_match
# ---------------------------------------------------------------------------


class TestFuzzyImageMatch:
    def test_matches_image_url(self):
        assert fuzzy_image_match("mlflow", "quay.io/rhoai/odh-mlflow-rhel9")

    def test_no_match(self):
        assert not fuzzy_image_match("vllm", "quay.io/rhoai/odh-mlflow-rhel9")

    def test_underscore_in_search(self):
        assert fuzzy_image_match("nemo_guardrails", "quay.io/rhoai/odh-nemo-guardrails-rhel9")


# ---------------------------------------------------------------------------
# scan_permanent_exclusions
# ---------------------------------------------------------------------------


_POLICY_YAML = """\
apiVersion: appstudio.redhat.com/v1alpha1
kind: EnterpriseContractPolicy
spec:
  sources:
    - name: rhoai-registry-prod
      policy:
        - oci::quay.io/conforma/release-policy:konflux
      config:
        include:
          - '@redhat'
        exclude:
          # https://issues.redhat.com/browse/KONFLUX-7113
          - cve.cve_blockers
          # CUDA notebooks, https://issues.redhat.com/browse/RHOAIENG-33412
          - rpm_signature.allowed:9cd0a493d42d0685
      volatileConfig:
        exclude:
          - value: hermetic_task.hermetic
            componentNames:
              - odh-mlflow-v3-3
            effectiveUntil: "2026-10-10T00:00:00Z"
            reference: https://issues.redhat.com/browse/PSX-1089
"""


class TestScanPermanentExclusions:
    def test_finds_permanent_exclusions(self, tmp_path):
        policy_dir = tmp_path / "config" / "stone" / "product" / "EnterpriseContractPolicy"
        policy_dir.mkdir(parents=True)
        (policy_dir / "registry-rhoai-prod.yaml").write_text(_POLICY_YAML)

        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            results = scan_permanent_exclusions(tmp_path, "prod")

        assert len(results) == 2
        assert results[0]["rule"] == "cve.cve_blockers"
        assert results[0]["type"] == "permanent"
        assert results[0]["scope"] == "permanent"
        assert results[0]["reference"] == "https://issues.redhat.com/browse/KONFLUX-7113"
        assert results[1]["rule"] == "rpm_signature.allowed:9cd0a493d42d0685"
        assert results[1]["reference"] == "https://issues.redhat.com/browse/RHOAIENG-33412"

    def test_skips_volatile_section(self, tmp_path):
        policy_dir = tmp_path / "config" / "stone" / "product" / "EnterpriseContractPolicy"
        policy_dir.mkdir(parents=True)
        (policy_dir / "registry-rhoai-prod.yaml").write_text(_POLICY_YAML)

        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            results = scan_permanent_exclusions(tmp_path, "prod")

        rules = [r["rule"] for r in results]
        assert "hermetic_task.hermetic" not in rules

    def test_empty_when_no_policy_files(self, tmp_path):
        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            results = scan_permanent_exclusions(tmp_path, "prod")
        assert results == []

    def test_filters_by_environment(self, tmp_path):
        policy_dir = tmp_path / "config" / "stone" / "product" / "EnterpriseContractPolicy"
        policy_dir.mkdir(parents=True)
        (policy_dir / "registry-rhoai-stage.yaml").write_text(_POLICY_YAML)

        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            results = scan_permanent_exclusions(tmp_path, "prod")
        assert results == []


# ---------------------------------------------------------------------------
# scan_self_service_exceptions
# ---------------------------------------------------------------------------


class TestScanSelfServiceExceptions:
    def test_parses_flat_yaml_list(self, tmp_path):
        exceptions_dir = tmp_path / "exceptions"
        exceptions_dir.mkdir()
        data = [
            {
                "value": "hermetic_task.hermetic",
                "componentNames": ["odh-mlflow-v3-3"],
                "effectiveUntil": "2026-10-10T00:00:00Z",
                "reference": "https://issues.redhat.com/browse/PSX-1089",
            },
        ]
        (exceptions_dir / "registry-rhoai-prod.yaml").write_text(yaml.dump(data))

        results = scan_self_service_exceptions(tmp_path, "prod")
        assert len(results) == 1
        assert results[0]["rule"] == "hermetic_task.hermetic"
        assert results[0]["scope"] == "component"
        assert results[0]["component_names"] == ["odh-mlflow-v3-3"]
        assert results[0]["type"] == "self-service"

    def test_handles_imageRef(self, tmp_path):
        exceptions_dir = tmp_path / "exceptions"
        exceptions_dir.mkdir()
        data = [{"value": "schedule.weekday_restriction", "imageRef": "sha256:abcdef1234567890"}]
        (exceptions_dir / "fbc-rhoai-prod.yaml").write_text(yaml.dump(data))

        results = scan_self_service_exceptions(tmp_path, "prod")
        assert len(results) == 1
        assert results[0]["scope"] == "unscoped"

    def test_handles_imageUrl(self, tmp_path):
        exceptions_dir = tmp_path / "exceptions"
        exceptions_dir.mkdir()
        data = [
            {
                "value": "hermetic_task.hermetic",
                "imageUrl": "quay.io/rhoai/odh-mlflow-rhel9",
                "effectiveUntil": "2026-10-10T00:00:00Z",
            }
        ]
        (exceptions_dir / "registry-rhoai-prod.yaml").write_text(yaml.dump(data))

        results = scan_self_service_exceptions(tmp_path, "prod")
        assert len(results) == 1
        assert results[0]["scope"] == "image"
        assert results[0]["image_url"] == "quay.io/rhoai/odh-mlflow-rhel9"

    def test_filters_by_environment(self, tmp_path):
        exceptions_dir = tmp_path / "exceptions"
        exceptions_dir.mkdir()
        data = [{"value": "some.rule", "effectiveUntil": "2026-12-01T00:00:00Z"}]
        (exceptions_dir / "registry-rhoai-stage.yaml").write_text(yaml.dump(data))

        results = scan_self_service_exceptions(tmp_path, "prod")
        assert results == []

    def test_skips_missing_dir(self, tmp_path):
        results = scan_self_service_exceptions(tmp_path, "prod")
        assert results == []

    def test_skips_invalid_yaml(self, tmp_path):
        exceptions_dir = tmp_path / "exceptions"
        exceptions_dir.mkdir()
        (exceptions_dir / "registry-rhoai-prod.yaml").write_text("{{invalid yaml")

        results = scan_self_service_exceptions(tmp_path, "prod")
        assert results == []


# ---------------------------------------------------------------------------
# search_exceptions_for_components
# ---------------------------------------------------------------------------


class TestSearchExceptionsForComponents:
    @pytest.fixture()
    def repo_tree(self, tmp_path):
        """Create a minimal repo tree with policy + self-service exception files."""
        policy_dir = tmp_path / "config" / "stone" / "product" / "EnterpriseContractPolicy"
        policy_dir.mkdir(parents=True)
        (policy_dir / "registry-rhoai-prod.yaml").write_text(_POLICY_YAML)

        exceptions_dir = tmp_path / "exceptions"
        exceptions_dir.mkdir()
        ss_data = [
            {
                "value": "test.some_rule",
                "componentNames": ["odh-nemo-guardrails-v3-5"],
                "effectiveUntil": "2026-12-01T00:00:00Z",
                "reference": "https://issues.redhat.com/browse/TEST-1",
            },
        ]
        (exceptions_dir / "registry-rhoai-prod.yaml").write_text(yaml.dump(ss_data))
        return tmp_path

    def test_finds_volatile_by_component(self, repo_tree):
        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            result = search_exceptions_for_components(
                ["mlflow"],
                environment="prod",
                clone_dir=repo_tree,
                refresh=False,
            )

        component_matches = [m for m in result["matches"] if m["scope"] == "component"]
        assert any("mlflow" in m.get("matched_search_terms", []) for m in component_matches)

    def test_finds_permanent_always(self, repo_tree):
        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            result = search_exceptions_for_components(
                ["mlflow"],
                environment="prod",
                clone_dir=repo_tree,
                refresh=False,
            )

        permanent_matches = [m for m in result["matches"] if m["type"] == "permanent"]
        assert len(permanent_matches) == 2

    def test_finds_self_service_by_component(self, repo_tree):
        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            result = search_exceptions_for_components(
                ["nemo-guardrails"],
                environment="prod",
                clone_dir=repo_tree,
                refresh=False,
            )

        ss_matches = [m for m in result["matches"] if m["type"] == "self-service"]
        assert any("nemo-guardrails" in m.get("matched_search_terms", []) for m in ss_matches)

    def test_fuzzy_matches_underscore_hyphen(self, repo_tree):
        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            result = search_exceptions_for_components(
                ["nemo_guardrails"],
                environment="prod",
                clone_dir=repo_tree,
                refresh=False,
            )

        ss_matches = [m for m in result["matches"] if m["type"] == "self-service" and m["scope"] == "component"]
        assert len(ss_matches) == 1

    def test_no_match_returns_only_unscoped_and_permanent(self, repo_tree):
        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            result = search_exceptions_for_components(
                ["nonexistent-component"],
                environment="prod",
                clone_dir=repo_tree,
                refresh=False,
            )

        for m in result["matches"]:
            assert m["scope"] in ("unscoped", "permanent")

    def test_summary_counts(self, repo_tree):
        with patch.object(
            exception_scanner, "_get_conforma_policy_dir", return_value="config/stone/product/EnterpriseContractPolicy"
        ):
            result = search_exceptions_for_components(
                ["mlflow"],
                environment="prod",
                clone_dir=repo_tree,
                refresh=False,
            )

        summary = result["summary"]
        assert summary["total_matches"] == summary["volatile"] + summary["permanent"] + summary["self_service"]

    def test_refresh_calls_git(self, repo_tree):
        with (
            patch.object(
                exception_scanner,
                "_get_conforma_policy_dir",
                return_value="config/stone/product/EnterpriseContractPolicy",
            ),
            patch.object(exception_scanner, "_refresh_clone") as mock_refresh,
        ):
            search_exceptions_for_components(
                ["mlflow"],
                environment="prod",
                clone_dir=repo_tree,
                refresh=True,
            )
        mock_refresh.assert_called_once_with(repo_tree)

    def test_no_refresh_skips_git(self, repo_tree):
        with (
            patch.object(
                exception_scanner,
                "_get_conforma_policy_dir",
                return_value="config/stone/product/EnterpriseContractPolicy",
            ),
            patch.object(exception_scanner, "_refresh_clone") as mock_refresh,
        ):
            search_exceptions_for_components(
                ["mlflow"],
                environment="prod",
                clone_dir=repo_tree,
                refresh=False,
            )
        mock_refresh.assert_not_called()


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
        """Context-based environment discovery works with --find-expired."""
        run_dir, work_dir = self._setup_run(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["manage_exceptions.py", "--find-expired"])

        with patch.object(exception_scanner, "_clone_repo", side_effect=Exception("should not clone")):
            with patch.object(mod, "cmd_find_expired", return_value=0) as mock_cmd:
                rc = mod.main()

        assert rc == 0
        called_args = mock_cmd.call_args[0][0]
        assert called_args.environment == "prod"

    def test_no_context_requires_environment(self, tmp_path, monkeypatch):
        """Without context and without --environment, main() exits with error."""
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["manage_exceptions.py", "--find-expired"])

        with pytest.raises(SystemExit):
            mod.main()


class TestManageExceptionsLocalHelpers:
    def test_environment_policy_configuration_and_files(self, tmp_path, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "apps.example.test")
        assert mod._get_conforma_policy_dir() == "config/apps.example.test/product/EnterpriseContractPolicy"
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/custom")
        assert mod._get_conforma_policy_dir() == "config/custom"
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_DIR")
        assert mod._get_conforma_policy_dir() == ""
        monkeypatch.delenv("KONFLUX_APPLICATION_SLUG", raising=False)
        assert mod._get_application_slug() == "rhoai"
        monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "fbc")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/custom")

        policy_dir = tmp_path / "config" / "custom"
        policy_dir.mkdir(parents=True)
        wanted = policy_dir / "registry-fbc-prod.yaml"
        wanted.write_text("data")
        (policy_dir / "registry-rhoai-prod.yaml").write_text("data")
        (policy_dir / "registry-fbc-prod.txt").write_text("data")
        assert mod._get_policy_files(tmp_path, "prod") == [wanted]
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "")
        assert mod._get_policy_files(tmp_path, "prod") == []
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "missing")
        assert mod._get_policy_files(tmp_path, "prod") == []

    def test_comment_reference_and_volatile_helpers(self):
        lines = ["  # first", "  # second", "  - value: rule", "    reference: https://example.test/1"]
        assert mod._extract_comment_header(lines, 2, "  ") == ["# first", "# second"]
        assert mod._extract_comment_header(lines, 2, "    ") == []
        assert mod._extract_reference(lines, 2, 4) == "https://example.test/1"
        assert mod._extract_reference(lines, 0, 2) is None
        result = mod._volatile_to_result({"file": "a", "rule": "r"})
        assert result == {
            "file": "a",
            "rule": "r",
            "type": "volatile",
            "component_names": [],
            "image_url": "",
            "effective_until": None,
            "reference": None,
            "comment_header_lines": [],
        }
        assert mod._parse_effective_until({}) is None
        assert mod._parse_effective_until({"effective_until": "2026-01-02T03:04:05Z"}).tzinfo is not None
        assert mod._parse_effective_until({"effective_until": "bad"}) is None
        with pytest.raises(AttributeError):
            mod._parse_effective_until({"effective_until": 123})

    def test_clone_and_refresh_paths(self, tmp_path, monkeypatch):
        policy = "config/policy"
        monkeypatch.setattr(mod, "_get_conforma_policy_dir", lambda: policy)
        existing = tmp_path / "existing"
        (existing / policy).mkdir(parents=True)
        with patch.object(mod, "_refresh_clone") as refresh:
            assert mod._clone_repo(existing) == (existing, False)
        refresh.assert_called_once_with(existing)

        nested = tmp_path / "nested"
        (nested / "repo" / policy).mkdir(parents=True)
        with patch.object(mod, "_refresh_clone") as refresh:
            assert mod._clone_repo(nested) == (nested / "repo", False)
        refresh.assert_called_once_with(nested / "repo")

        no_policy = tmp_path / "no-policy"
        no_policy.mkdir()
        monkeypatch.setattr(mod, "WORK_DIR", tmp_path / "work-no-policy")
        with (
            patch.object(mod, "_get_authenticated_repo_url", return_value="url"),
            patch.object(mod, "_run_git"),
        ):
            repository, is_temp = mod._clone_repo(no_policy)
        assert repository.name == "repo"
        assert is_temp is True

        monkeypatch.setattr(mod, "WORK_DIR", tmp_path / "work")
        with (
            patch.object(mod, "_get_authenticated_repo_url", return_value="https://git.example/repo.git"),
            patch.object(mod, "_run_git") as run_git,
        ):
            destination, is_temp = mod._clone_repo(tmp_path / "not-a-clone")
        assert destination.parent.parent == tmp_path / "work"
        assert is_temp is True
        assert run_git.call_count == 2
        assert run_git.call_args_list[0].kwargs == {"timeout": 300}
        assert run_git.call_args_list[1].args[0][:3] == ["git", "sparse-checkout", "set"]

        monkeypatch.setattr(mod, "_get_conforma_policy_dir", lambda: "")
        with (
            patch.object(mod, "_get_authenticated_repo_url", return_value="url"),
            patch.object(mod, "_run_git") as run_git,
        ):
            destination, is_temp = mod._clone_repo(None)
        assert is_temp is True
        assert run_git.call_count == 2
        assert destination.name == "repo"

        with patch.object(mod, "_run_git") as run_git:
            mod._refresh_clone(existing)
        assert run_git.call_count == 2
        assert run_git.call_args_list[0].kwargs == {"cwd": existing, "timeout": 120}
        assert run_git.call_args_list[1].kwargs == {"cwd": existing, "timeout": 30}

    def test_clone_without_sparse_paths(self, tmp_path, monkeypatch):
        """Exercise the false branch of the optional sparse-checkout step."""
        monkeypatch.setattr(mod, "WORK_DIR", tmp_path / "work")
        monkeypatch.setattr(mod, "_get_conforma_policy_dir", lambda: "config/policy")
        with (
            patch.object(mod, "_get_authenticated_repo_url", return_value="url"),
            patch.object(mod, "_run_git") as run_git,
        ):
            previous_trace = sys.gettrace()

            def trace(frame, event, arg):
                if previous_trace is not None:
                    previous_trace(frame, event, arg)
                if frame.f_code is mod._clone_repo.__code__ and event == "line" and frame.f_lineno == 216:
                    frame.f_locals["sparse_paths"] = []
                return trace

            sys.settrace(trace)
            try:
                repository, is_temp = mod._clone_repo(None)
            finally:
                sys.settrace(previous_trace)

        assert repository.name == "repo"
        assert is_temp is True
        assert run_git.call_count == 1

    def test_loading_and_rule_matching(self, tmp_path):
        wrapped = tmp_path / "wrapped.yaml"
        wrapped.write_text(yaml.safe_dump({"violation_data": {"x": 1}}))
        plain = tmp_path / "plain.yaml"
        plain.write_text(yaml.safe_dump({"x": 2}))
        assert mod._load_violations(wrapped) == {"x": 1}
        assert mod._load_violations(plain) == {"x": 2}
        assert mod._match_rule_in_violations("a", {"a": {}}) == ("exact", {})
        assert mod._match_rule_in_violations("a:detail", {"x": {"base_code": "a"}}) == ("prefix", {"base_code": "a"})
        assert mod._match_rule_in_violations("a", {"a:detail": {}}) == ("prefix", {})
        assert mod._match_rule_in_violations("a", {"x": {}, "a:detail": {}}) == ("prefix", {})
        assert mod._match_rule_in_violations("missing", {}) == ("none", None)


class TestAssessment:
    @pytest.mark.parametrize(
        ("classification", "unscoped", "expired", "expected"),
        [
            ("no_longer_needed", False, True, "remove"),
            ("still_needed", False, False, "keep"),
            ("still_needed", False, True, "extend"),
            ("still_needed", True, True, "extend_and_modernize"),
            ("partially_needed", False, False, "narrow"),
            ("partially_needed", True, False, "modernize_and_narrow"),
            ("partially_needed", False, True, "narrow_and_extend"),
            ("partially_needed", True, True, "modernize_and_narrow"),
            ("other", False, True, "review"),
        ],
    )
    def test_recommend_action(self, classification, unscoped, expired, expected):
        assert mod._recommend_action(classification, unscoped, expired) == expected

    def test_assess_no_match(self):
        result = mod.assess_exception(_exception(), {}, ["3.5"], {"3.5": "url"})
        assert result["classification"] == "no_longer_needed"
        assert result["evidence"]["report_urls"] == {"3.5": "url"}
        assert result["recommended_action"] == "remove"

    @pytest.mark.parametrize(
        ("components", "releases", "expected", "action"),
        [
            (["a", "b"], {"r1": ["a", "b"], "r2": []}, "still_needed", "extend"),
            (["a", "b"], {"r1": ["a"], "r2": []}, "partially_needed", "narrow_and_extend"),
            (["a", "b"], {"r1": [], "r2": []}, "no_longer_needed", "remove"),
        ],
    )
    def test_assess_component_scopes(self, components, releases, expected, action):
        exc = _exception(component_names=components, has_component_names=True)
        result = mod.assess_exception(exc, {"rule.one": {"releases": releases}}, list(releases))
        assert result["classification"] == expected
        assert result["recommended_action"] == action

    def test_assess_unscoped_and_report_url_filtering(self):
        exc = _exception(has_component_names=False, is_unscoped=True, is_expired=False)
        result = mod.assess_exception(
            exc,
            {"rule.one": {"releases": {"r1": ["a"], "r2": []}}},
            ["r1", "r2"],
            {"r1": "report", "r2": ""},
        )
        assert result["classification"] == "still_needed"
        assert result["recommended_action"] == "keep"
        assert result["evidence"]["report_urls"] == {"r1": "report"}


class TestCommandHandlers:
    def test_find_commands_success_and_clone_error(self, capsys):
        exceptions = [{"has_component_names": True, "is_unscoped": False, "is_expired": True}]
        with (
            patch.object(mod, "_clone_repo", return_value=(Path("repo"), False)),
            patch.object(mod, "scan_all_exceptions", return_value=exceptions),
            patch.object(mod, "filter_expired", return_value=exceptions),
        ):
            assert mod.cmd_find_expired(_args()) == 0
        assert "total_expired: 1" in capsys.readouterr().out

        with patch.object(mod, "_clone_repo", side_effect=subprocess.CalledProcessError(1, "git", stderr="offline")):
            assert mod.cmd_find_expired(_args()) == 1
        assert "Error cloning repo: offline" in capsys.readouterr().err

        annotated = [{"has_component_names": False, "is_expired": False, "is_unscoped": True}]
        with (
            patch.object(mod, "_clone_repo", return_value=(Path("repo"), True)),
            patch.object(mod, "scan_all_exceptions", return_value=[]),
            patch.object(mod, "annotate_expiry", return_value=annotated),
            patch.object(mod.shutil, "rmtree") as remove,
        ):
            assert mod.cmd_find_all(_args()) == 0
        remove.assert_called_once_with(Path("repo").parent, ignore_errors=True)

    def test_assess_commands_success_errors_and_output(self, tmp_path, capsys):
        violations_path = tmp_path / "violations.yaml"
        violations_path.write_text(yaml.safe_dump({"violation_data": {"violations_by_rule": {}, "releases": []}}))
        args = _args(violations_input=str(violations_path), output=str(tmp_path / "out.yaml"))
        with (
            patch.object(mod, "_clone_repo", return_value=(tmp_path, False)),
            patch.object(mod, "scan_all_exceptions", return_value=[]),
            patch.object(mod, "filter_expired", return_value=[]),
        ):
            assert mod.cmd_assess_expired(args) == 0
        assert (tmp_path / "out.yaml").is_file()
        assert "Wrote assessed exceptions" in capsys.readouterr().err
        assert mod.cmd_assess_expired(_args(violations_input=str(tmp_path / "missing"))) == 1

        with (
            patch.object(mod, "_clone_repo", return_value=(tmp_path, False)),
            patch.object(mod, "scan_all_exceptions", return_value=[]),
            patch.object(mod, "annotate_expiry", return_value=[]),
        ):
            assert mod.cmd_assess_all(_args(violations_input=str(violations_path), output=None)) == 0
        assert "total_active: 0" in capsys.readouterr().out

        with patch.object(mod, "_clone_repo", side_effect=subprocess.CalledProcessError(1, "git", output="failed")):
            assert mod.cmd_assess_all(_args(violations_input=str(violations_path))) == 1
        assert "Error cloning repo: failed" in capsys.readouterr().err

    def test_assess_optional_metadata_and_temp_cleanup(self, tmp_path, capsys):
        violations_path = tmp_path / "violations.yaml"
        violations_path.write_text(
            yaml.safe_dump(
                {
                    "violation_data": {
                        "violations_by_rule": {"rule.one": {"releases": {"r1": ["component-a"]}}},
                        "releases": ["r1"],
                        "report_urls": {"r1": "report"},
                        "report_created_at": {"r1": "created"},
                        "failed_releases": ["r2"],
                    }
                }
            )
        )
        exc = _exception()
        with (
            patch.object(mod, "_clone_repo", return_value=(tmp_path / "repo", True)),
            patch.object(mod, "scan_all_exceptions", return_value=[exc]),
            patch.object(mod, "filter_expired", return_value=[exc]),
            patch.object(mod.shutil, "rmtree") as remove,
        ):
            assert mod.cmd_assess_expired(_args(violations_input=str(violations_path))) == 0
        remove.assert_called_once_with((tmp_path / "repo").parent, ignore_errors=True)
        assert "report_created_at:" in capsys.readouterr().out

    def test_find_all_clone_error(self, capsys):
        with patch.object(mod, "_clone_repo", side_effect=subprocess.CalledProcessError(1, "git", output="failed")):
            assert mod.cmd_find_all(_args()) == 1
        assert "Error cloning repo: failed" in capsys.readouterr().err

    def test_find_expired_temp_cleanup(self, tmp_path):
        with (
            patch.object(mod, "_clone_repo", return_value=(tmp_path / "repo", True)),
            patch.object(mod, "scan_all_exceptions", return_value=[]),
            patch.object(mod, "filter_expired", return_value=[]),
            patch.object(mod.shutil, "rmtree") as remove,
        ):
            assert mod.cmd_find_expired(_args()) == 0
        remove.assert_called_once_with((tmp_path / "repo").parent, ignore_errors=True)

    def test_search_handler_success_and_error(self, capsys):
        result = {
            "search_terms": ["mlflow"],
            "matches": [],
            "summary": {"total_matches": 0, "volatile": 0, "permanent": 0, "self_service": 0},
        }
        with patch.object(mod, "search_exceptions_for_components", return_value=result) as search:
            assert mod.cmd_search_by_component(_args(no_refresh=False)) == 0
        assert search.call_args.kwargs["refresh"] is True
        assert '"total_matches": 0' in capsys.readouterr().out
        with patch.object(
            mod,
            "search_exceptions_for_components",
            side_effect=subprocess.CalledProcessError(1, "git", stderr="no repo"),
        ):
            assert mod.cmd_search_by_component(_args()) == 1


class TestMainDispatch:
    @pytest.mark.parametrize(
        ("flag", "handler"),
        [
            ("--find-expired", "cmd_find_expired"),
            ("--find-all", "cmd_find_all"),
            ("--assess-expired", "cmd_assess_expired"),
            ("--assess-all", "cmd_assess_all"),
            ("--search-by-component", "cmd_search_by_component"),
        ],
    )
    def test_dispatches_commands(self, monkeypatch, flag, handler):
        argv = ["manage_exceptions.py", flag]
        argv.extend(["--environment", "prod"])
        if flag == "--search-by-component":
            argv.append("--components")
            argv.append("mlflow")
        if flag in ("--assess-expired", "--assess-all"):
            argv.extend(["--violations-input", "violations.yaml"])
        monkeypatch.setattr("sys.argv", argv)
        with (
            patch.object(conforma_context_ops, "discover_run_dir", return_value=None),
            patch.object(conforma_context_ops, "load", return_value=None),
            patch.object(mod, handler, return_value=7) as command,
        ):
            assert mod.main() == 7
        command.assert_called_once()

    def test_main_validation_and_context_defaults(self, monkeypatch, tmp_path):
        monkeypatch.setattr("sys.argv", ["manage_exceptions.py", "--assess-all", "--environment", "prod"])
        with (
            patch.object(conforma_context_ops, "discover_run_dir", return_value=None),
            patch.object(conforma_context_ops, "load", return_value=None),
            pytest.raises(SystemExit),
        ):
            mod.main()
        monkeypatch.setattr("sys.argv", ["manage_exceptions.py", "--search-by-component", "--environment", "prod"])
        with (
            patch.object(conforma_context_ops, "discover_run_dir", return_value=None),
            patch.object(conforma_context_ops, "load", return_value=None),
            pytest.raises(SystemExit),
        ):
            mod.main()

        monkeypatch.setattr("sys.argv", ["manage_exceptions.py", "--find-expired", "--run-dir", "missing"])
        with (
            patch.object(conforma_context_ops, "discover_run_dir", return_value=tmp_path),
            patch.object(conforma_context_ops, "load", side_effect=FileNotFoundError),
            pytest.raises(FileNotFoundError),
        ):
            mod.main()

        monkeypatch.setattr("sys.argv", ["manage_exceptions.py", "--find-expired", "--environment", "prod"])
        with (
            patch.object(conforma_context_ops, "discover_run_dir", side_effect=FileNotFoundError),
            patch.object(mod, "cmd_find_expired", return_value=0),
        ):
            assert mod.main() == 0

        monkeypatch.setattr("sys.argv", ["manage_exceptions.py", "--assess-all", "--environment", "prod"])
        with pytest.raises(SystemExit):
            mod.main()

        monkeypatch.setattr("sys.argv", ["manage_exceptions.py", "--search-by-component", "--environment", "prod"])
        with pytest.raises(SystemExit):
            mod.main()

        context = {"environment": "stage"}
        monkeypatch.setattr("sys.argv", ["manage_exceptions.py", "--find-expired"])
        with (
            patch.object(conforma_context_ops, "discover_run_dir", return_value=tmp_path),
            patch.object(conforma_context_ops, "load", return_value=context),
            patch.object(conforma_context_ops, "discover_work_dir", return_value=tmp_path / "work"),
            patch.object(mod, "cmd_find_expired", return_value=0) as command,
        ):
            assert mod.main() == 0
        assert command.call_args.args[0].environment == "stage"

    def test_script_entrypoint(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            "sys.argv",
            ["manage_exceptions.py", "--find-expired", "--environment", "prod", "--clone-dir", str(tmp_path)],
        )
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "")
        with patch("create_gitlab_mr._run_git"):
            with pytest.raises(SystemExit) as raised:
                runpy.run_path(str(Path(mod.__file__)), run_name="__main__")
        assert raised.value.code == 0
