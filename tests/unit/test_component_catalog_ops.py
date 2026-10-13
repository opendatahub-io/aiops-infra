"""Tests for scripts/component_catalog_ops.py."""

from __future__ import annotations

import json
import runpy
import subprocess
import sys
from types import SimpleNamespace

import pytest

import component_catalog_ops as mod
from component_catalog_ops import (
    _build_lookup_index,
    _extract_jira_component,
    _strip_os_suffix,
    _strip_version_suffix,
    extract_components_from_ticket,
    resolve_jira_component,
    resolve_jira_components,
)

MOCK_CATALOG = [
    {"name": "odh-workbench-jupyter-trustyai-cpu-py312-rhel9", "jira_components": ["Notebooks Server"]},
    {"name": "odh-dashboard-rhel9", "jira_components": ["Dashboard"]},
    {"name": "rhoai-fbc-fragment", "jira_components": ["Build and Release"]},
    {"name": "odh-vllm-cpu-rhel9", "jira_components": ["Serving"]},
    {"name": "odh-spark-operator-rhel9", "jira_components": ["Workload Orchestration"]},
    {"name": "odh-training-cuda128-torch29-py312-rhel9", "jira_components": ["Training"]},
    {"name": "odh-training-rocm64-torch29-py312-rhel9", "jira_components": ["Training"]},
    {"name": "odh-pipeline-runtime-datascience-cpu-py312-rhel9", "jira_components": ["Data Science Pipelines"]},
    {"name": "ray", "jira_components": ["Workload Orchestration"]},
    {"name": "odh-openvino-model-server-rhel9", "jira_components": ["Serving"]},
    # Midstream entry without odh- prefix (Konflux name adds odh-)
    {"name": "model-registry-job-async-upload", "jira_components": ["AI Hub"]},
    # Entry with singular field format (backward compat)
    {"name": "codeflare-operator", "jira_component": "Workload Orchestration"},
    # Entry without jira_component (unmapped)
    {"name": "openshift-utils", "jira_components": []},
    {"name": "tracer", "jira_components": []},
]


class TestStripVersionSuffix:
    def test_strip_ea_version(self):
        assert _strip_version_suffix("odh-dashboard-v3-5-ea-1") == "odh-dashboard"

    def test_strip_ga_version(self):
        assert _strip_version_suffix("rhoai-fbc-fragment-v3-5") == "rhoai-fbc-fragment"

    def test_strip_two_digit_version(self):
        assert _strip_version_suffix("odh-dashboard-v2-25") == "odh-dashboard"

    def test_no_version_suffix(self):
        assert _strip_version_suffix("rhoai-fbc-fragment") == "rhoai-fbc-fragment"

    def test_digits_in_base_name(self):
        assert (
            _strip_version_suffix("odh-training-cuda128-torch29-py312-v3-5-ea-1")
            == "odh-training-cuda128-torch29-py312"
        )

    def test_digits_in_base_no_version(self):
        assert _strip_version_suffix("odh-training-cuda128-torch29-py312") == "odh-training-cuda128-torch29-py312"

    def test_rocm_with_version(self):
        assert (
            _strip_version_suffix("odh-training-rocm64-torch29-py312-v3-5-ea-1") == "odh-training-rocm64-torch29-py312"
        )


class TestStripOsSuffix:
    def test_strip_rhel9(self):
        assert _strip_os_suffix("odh-dashboard-rhel9") == "odh-dashboard"

    def test_strip_ubi9(self):
        assert _strip_os_suffix("odh-dashboard-ubi9") == "odh-dashboard"

    def test_no_os_suffix(self):
        assert _strip_os_suffix("rhoai-fbc-fragment") == "rhoai-fbc-fragment"

    def test_rhel8(self):
        assert _strip_os_suffix("some-image-rhel8") == "some-image"

    def test_digits_in_base(self):
        assert _strip_os_suffix("odh-training-cuda128-torch29-py312-rhel9") == "odh-training-cuda128-torch29-py312"


class TestExtractJiraComponent:
    def test_list_format(self):
        assert _extract_jira_component({"jira_components": ["AI Hub"]}) == "AI Hub"

    def test_string_format(self):
        assert _extract_jira_component({"jira_component": "Dashboard"}) == "Dashboard"

    def test_empty_list(self):
        assert _extract_jira_component({"jira_components": []}) is None

    def test_no_field(self):
        assert _extract_jira_component({"name": "test"}) is None

    def test_list_takes_first(self):
        assert _extract_jira_component({"jira_components": ["A", "B"]}) == "A"


class TestBuildLookupIndex:
    def test_includes_raw_and_stripped(self):
        index = _build_lookup_index(MOCK_CATALOG)
        assert index["odh-dashboard-rhel9"] == "Dashboard"
        assert index["odh-dashboard"] == "Dashboard"

    def test_bare_names_included(self):
        index = _build_lookup_index(MOCK_CATALOG)
        assert index["rhoai-fbc-fragment"] == "Build and Release"
        assert index["ray"] == "Workload Orchestration"

    def test_unmapped_excluded(self):
        index = _build_lookup_index(MOCK_CATALOG)
        assert "openshift-utils" not in index
        assert "tracer" not in index

    def test_odh_prefix_added(self):
        index = _build_lookup_index(MOCK_CATALOG)
        assert index["odh-model-registry-job-async-upload"] == "AI Hub"

    def test_singular_field_compat(self):
        index = _build_lookup_index(MOCK_CATALOG)
        assert index["codeflare-operator"] == "Workload Orchestration"

    def test_repo_basename_in_index(self):
        catalog = [
            {
                "name": "odh-vllm-gaudi-rhel9",
                "jira_components": ["Model Runtimes"],
                "repos": ["red-hat-data-services/vllm-gaudi"],
            },
        ]
        index = _build_lookup_index(catalog)
        assert index["vllm-gaudi"] == "Model Runtimes"
        assert index["odh-vllm-gaudi"] == "Model Runtimes"

    def test_repo_underscore_normalized(self):
        catalog = [
            {
                "name": "odh-openvino-model-server-rhel9",
                "jira_components": ["Model Runtimes"],
                "repos": ["red-hat-data-services/openvino_model_server"],
            },
        ]
        index = _build_lookup_index(catalog)
        assert index["openvino_model_server"] == "Model Runtimes"
        assert index["openvino-model-server"] == "Model Runtimes"
        assert index["odh-openvino-model-server"] == "Model Runtimes"


class TestResolveJiraComponent:
    def test_exact_match(self):
        assert resolve_jira_component("odh-dashboard-rhel9", MOCK_CATALOG) == "Dashboard"

    def test_version_stripped_match(self):
        assert resolve_jira_component("odh-dashboard-v3-5-ea-1", MOCK_CATALOG) == "Dashboard"

    def test_bare_name_with_version(self):
        assert resolve_jira_component("rhoai-fbc-fragment-v3-5", MOCK_CATALOG) == "Build and Release"

    def test_bare_name_no_version(self):
        assert resolve_jira_component("rhoai-fbc-fragment", MOCK_CATALOG) == "Build and Release"

    def test_digits_in_base_with_version(self):
        assert resolve_jira_component("odh-training-cuda128-torch29-py312-v3-5-ea-1", MOCK_CATALOG) == "Training"

    def test_rocm_with_version(self):
        assert resolve_jira_component("odh-training-rocm64-torch29-py312-v3-5-ea-1", MOCK_CATALOG) == "Training"

    def test_unmapped_returns_none(self):
        assert resolve_jira_component("some-unknown-component-v3-5", MOCK_CATALOG) is None

    def test_bare_unmapped_returns_none(self):
        assert resolve_jira_component("openshift-utils", MOCK_CATALOG) is None

    def test_pipeline_runtime(self):
        assert (
            resolve_jira_component("odh-pipeline-runtime-datascience-cpu-py312-v3-5-ea-1", MOCK_CATALOG)
            == "Data Science Pipelines"
        )

    def test_odh_prefix_match(self):
        assert resolve_jira_component("odh-model-registry-job-async-upload-v3-4", MOCK_CATALOG) == "AI Hub"

    def test_singular_field_compat(self):
        assert resolve_jira_component("odh-codeflare-operator-v3-5", MOCK_CATALOG) == "Workload Orchestration"

    def test_os_suffix_input_stripped(self):
        assert resolve_jira_component("odh-dashboard-rhel9", MOCK_CATALOG) == "Dashboard"

    def test_os_suffix_input_on_catalog_without_os(self):
        """Image name with OS suffix resolves via OS-strip + odh-prefix matching."""
        catalog = [{"name": "vllm", "jira_components": ["Model Runtimes"]}]
        assert resolve_jira_component("odh-vllm-rhel9", catalog) == "Model Runtimes"
        assert resolve_jira_component("vllm-rhel9", catalog) == "Model Runtimes"


class TestResolveJiraComponents:
    def test_batch_resolution(self):
        names = [
            "odh-dashboard-v3-5-ea-1",
            "rhoai-fbc-fragment-v3-5",
            "odh-vllm-cpu-v3-5-ea-1",
        ]
        result = resolve_jira_components(names, MOCK_CATALOG)
        assert result == {
            "odh-dashboard-v3-5-ea-1": "Dashboard",
            "rhoai-fbc-fragment-v3-5": "Build and Release",
            "odh-vllm-cpu-v3-5-ea-1": "Serving",
        }

    def test_mixed_mapped_and_unmapped(self):
        names = ["odh-dashboard-v3-5-ea-1", "some-unknown-v3-5"]
        result = resolve_jira_components(names, MOCK_CATALOG)
        assert result["odh-dashboard-v3-5-ea-1"] == "Dashboard"
        assert result["some-unknown-v3-5"] is None

    def test_multiple_map_to_same_component(self):
        names = [
            "odh-training-cuda128-torch29-py312-v3-5-ea-1",
            "odh-training-rocm64-torch29-py312-v3-5-ea-1",
        ]
        result = resolve_jira_components(names, MOCK_CATALOG)
        assert result["odh-training-cuda128-torch29-py312-v3-5-ea-1"] == "Training"
        assert result["odh-training-rocm64-torch29-py312-v3-5-ea-1"] == "Training"

    def test_empty_list(self):
        assert resolve_jira_components([], MOCK_CATALOG) == {}

    def test_all_unmapped(self):
        names = ["foo-v3-5", "bar-v2-25"]
        result = resolve_jira_components(names, MOCK_CATALOG)
        assert all(v is None for v in result.values())


class TestExtractComponentsFromTicket:
    def test_from_exception_label(self):
        labels = [
            "conforma-exception-ai-skill",
            "Exception-hermetic_task.hermetic:odh-dashboard-v3-5-ea-1",
            "conforma-violation",
        ]
        result = extract_components_from_ticket(labels, None)
        assert result == ["odh-dashboard-v3-5-ea-1"]

    def test_from_exception_label_space_separator(self):
        labels = ["Exception - rpm_signature.allowed:odh-vllm-cpu-v3-5-ea-1"]
        result = extract_components_from_ticket(labels, None)
        assert result == ["odh-vllm-cpu-v3-5-ea-1"]

    def test_from_plain_text_description(self):
        desc = "Affected images: odh-vllm-gaudi-rhel9, odh-vllm-cpu-rhel9 need legal review."
        result = extract_components_from_ticket([], desc)
        assert result == ["odh-vllm-cpu-rhel9", "odh-vllm-gaudi-rhel9"]

    def test_from_adf_description(self):
        adf = {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": "Container: odh-openvino-model-server-rhel9"}],
                }
            ],
        }
        result = extract_components_from_ticket([], adf)
        assert result == ["odh-openvino-model-server-rhel9"]

    def test_from_quay_url_in_description(self):
        desc = "See quay.io/rhoai/odh-spark-operator-rhel9@sha256:abc123 for details."
        result = extract_components_from_ticket([], desc)
        assert "odh-spark-operator-rhel9" in result

    def test_combined_labels_and_description(self):
        labels = ["Exception-rule:odh-dashboard-v3-5"]
        desc = "Also affected: odh-vllm-gaudi-rhel9"
        result = extract_components_from_ticket(labels, desc)
        assert "odh-dashboard-v3-5" in result
        assert "odh-vllm-gaudi-rhel9" in result

    def test_empty_inputs(self):
        assert extract_components_from_ticket([], None) == []
        assert extract_components_from_ticket([], "") == []
        assert extract_components_from_ticket(None, None) == []

    def test_deduplication(self):
        desc = "odh-vllm-gaudi-rhel9 and odh-vllm-gaudi-rhel9 again"
        result = extract_components_from_ticket([], desc)
        assert result == ["odh-vllm-gaudi-rhel9"]


class TestRepositoryOperations:
    def test_gitlab_host_and_project_environment(self, monkeypatch):
        monkeypatch.delenv("GITLAB_HOST", raising=False)
        with pytest.raises(RuntimeError, match="GITLAB_HOST not set"):
            mod._gitlab_host()
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        monkeypatch.setenv("COMPONENT_CATALOG_PROJECT", "group/catalog")
        assert mod._gitlab_host() == "gitlab.example"
        assert mod._catalog_project() == "group/catalog"

    def test_ensure_software_catalog_returns_when_query_exists(self, tmp_path, monkeypatch):
        query = tmp_path / mod._QUERY_SKILL_SUBPATH
        query.parent.mkdir(parents=True)
        query.write_text("# query")
        monkeypatch.setattr(mod, "tempfile", SimpleNamespace(mkdtemp=lambda **_: "unused"))
        mod._ensure_software_catalog(tmp_path)

    def test_ensure_software_catalog_clones_and_replaces_existing_skill(self, tmp_path, monkeypatch):
        import gitlab_ops

        clone_root = tmp_path / "clone"
        source = clone_root / ".claude/skills/software-catalog-query"
        (source / "scripts").mkdir(parents=True)
        (source / "scripts/query.py").write_text("print('ok')")
        destination = tmp_path / mod._QUERY_SKILL_SUBPATH.parent.parent
        destination.mkdir(parents=True)
        (destination / "old.py").write_text("old")
        monkeypatch.setattr(gitlab_ops, "authenticated_clone_url", lambda project: f"https://{project}")
        monkeypatch.setattr(gitlab_ops, "run_git", lambda *args, **kwargs: None)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(clone_root))
        mod._ensure_software_catalog(tmp_path)
        assert (destination / "scripts/query.py").read_text() == "print('ok')"

    def test_ensure_software_catalog_creates_new_skill_destination(self, tmp_path, monkeypatch):
        import gitlab_ops

        clone_root = tmp_path / "clone"
        source = clone_root / ".claude/skills/software-catalog-query/scripts"
        source.mkdir(parents=True)
        (source / "query.py").write_text("print('ok')")
        target = tmp_path / "target"
        target.mkdir()
        monkeypatch.setattr(gitlab_ops, "authenticated_clone_url", lambda _: "url")
        monkeypatch.setattr(gitlab_ops, "run_git", lambda *args, **kwargs: None)
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(clone_root))
        mod._ensure_software_catalog(target)
        assert (target / mod._QUERY_SKILL_SUBPATH).read_text() == "print('ok')"

    def test_ensure_software_catalog_reports_auth_and_layout_errors(self, tmp_path, monkeypatch):
        import gitlab_ops

        monkeypatch.setattr(
            gitlab_ops, "authenticated_clone_url", lambda _: (_ for _ in ()).throw(ValueError("missing auth"))
        )
        with pytest.raises(RuntimeError, match="Cannot clone software-catalog: missing auth"):
            mod._ensure_software_catalog(tmp_path)

        monkeypatch.setattr(gitlab_ops, "authenticated_clone_url", lambda _: "url")
        clone_root = tmp_path / "empty-clone"
        clone_root.mkdir()
        monkeypatch.setattr(mod.tempfile, "mkdtemp", lambda **_: str(clone_root))
        monkeypatch.setattr(gitlab_ops, "run_git", lambda *args, **kwargs: None)
        with pytest.raises(RuntimeError, match="does not contain"):
            mod._ensure_software_catalog(tmp_path)

    @pytest.mark.parametrize(
        ("exception", "message"),
        [
            (subprocess.CalledProcessError(1, "git", stderr="bad pull"), "git pull failed: bad pull"),
            (subprocess.TimeoutExpired("git", 1), "git pull timed out"),
            (RuntimeError("layout changed"), "layout changed"),
        ],
    )
    def test_existing_catalog_update_failures(self, tmp_path, monkeypatch, exception, message):
        import gitlab_ops

        target = tmp_path / "catalog"
        (target / ".git").mkdir(parents=True)
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        monkeypatch.setattr(gitlab_ops, "run_git", lambda *args, **kwargs: (_ for _ in ()).throw(exception))
        result = mod.ensure_catalog_repo(target)
        assert result == {"ok": False, "path": str(target), "error": message}

    def test_existing_catalog_update_success(self, tmp_path, monkeypatch):
        import gitlab_ops

        target = tmp_path / "catalog"
        (target / ".git").mkdir(parents=True)
        calls = []
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        monkeypatch.setattr(gitlab_ops, "run_git", lambda command, **kwargs: calls.append(command))
        monkeypatch.setattr(mod, "_ensure_software_catalog", lambda path: calls.append(["ensure", str(path)]))
        result = mod.ensure_catalog_repo(target)
        assert result["ok"] is True
        assert len(calls) == 4

    @pytest.mark.parametrize(
        ("setup", "message"),
        [
            ("auth", "missing auth"),
            ("called", "git clone failed: bad clone"),
            ("timeout", "git clone timed out"),
            ("runtime", "layout changed"),
        ],
    )
    def test_new_catalog_clone_failures(self, tmp_path, monkeypatch, setup, message):
        import gitlab_ops

        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        target = tmp_path / "catalog"
        if setup == "auth":
            monkeypatch.setattr(
                gitlab_ops, "authenticated_clone_url", lambda _: (_ for _ in ()).throw(ValueError("missing auth"))
            )
        else:
            monkeypatch.setattr(gitlab_ops, "authenticated_clone_url", lambda _: "url")
            error = {
                "called": subprocess.CalledProcessError(1, "git", stderr="bad clone"),
                "timeout": subprocess.TimeoutExpired("git", 1),
                "runtime": RuntimeError("layout changed"),
            }[setup]
            monkeypatch.setattr(gitlab_ops, "run_git", lambda *args, **kwargs: (_ for _ in ()).throw(error))
            monkeypatch.setattr(mod, "_ensure_software_catalog", lambda path: (_ for _ in ()).throw(error))
        result = mod.ensure_catalog_repo(target)
        assert result == {"ok": False, "path": str(target), "error": message}

    def test_new_catalog_clone_success(self, tmp_path, monkeypatch):
        import gitlab_ops

        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        monkeypatch.setenv("COMPONENT_CATALOG_PROJECT", "group/catalog")
        target = tmp_path / "nested/catalog"
        calls = []
        monkeypatch.setattr(gitlab_ops, "authenticated_clone_url", lambda project: "clone-url")
        monkeypatch.setattr(gitlab_ops, "run_git", lambda command, **kwargs: calls.append(command))
        monkeypatch.setattr(mod, "_ensure_software_catalog", lambda path: calls.append(["ensure", str(path)]))
        result = mod.ensure_catalog_repo(target)
        assert result == {"ok": True, "path": str(target), "error": None}
        assert calls[0] == ["git", "clone", "clone-url", str(target)]


class TestCatalogLoadingAndResolutionEdges:
    def test_run_query_success_and_invalid_results(self, tmp_path, monkeypatch):
        result = SimpleNamespace(returncode=0, stdout=json.dumps({"results": [{"name": "one"}]}), stderr="")
        monkeypatch.setattr(mod.subprocess, "run", lambda *args, **kwargs: result)
        assert mod._run_query(tmp_path / "query.py", "downstream") == [{"name": "one"}]

        monkeypatch.setattr(
            mod.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=2, stdout="", stderr="broken")
        )
        with pytest.raises(RuntimeError, match="exit 2"):
            mod._run_query(tmp_path / "query.py", "downstream")

        bad = SimpleNamespace(returncode=0, stdout=json.dumps({"results": {}}), stderr="")
        monkeypatch.setattr(mod.subprocess, "run", lambda *args, **kwargs: bad)
        with pytest.raises(RuntimeError, match="expected list"):
            mod._run_query(tmp_path / "query.py", "downstream")

    def test_load_catalog_merges_downstream_first_and_rejects_missing_script(self, tmp_path, monkeypatch):
        with pytest.raises(RuntimeError, match="query.py not found"):
            mod.load_catalog(tmp_path)
        query = tmp_path / mod._QUERY_SKILL_SUBPATH
        query.parent.mkdir(parents=True)
        query.write_text("# query")
        values = {
            "downstream": [{"name": "same", "tier": "down"}, {"name": ""}],
            "midstream": [{"name": "same", "tier": "mid"}, {"name": "other"}],
        }
        monkeypatch.setattr(mod, "_run_query", lambda _path, tier: values[tier])
        assert mod.load_catalog(tmp_path) == [{"name": "same", "tier": "down"}, {"name": "other"}]

    def test_resolution_uses_both_suffixes_and_returns_none(self):
        index = {"odh-dashboard": "Dashboard"}
        assert mod._resolve_single("odh-dashboard-rhel9", index) == "Dashboard"
        assert mod._resolve_single("odh-dashboard-rhel9-v3-5", index) == "Dashboard"
        assert mod._resolve_single("unknown-v3-5", index) is None

    def test_index_ignores_empty_repository_names(self):
        catalog = [{"name": "component", "jira_components": ["Area"], "repos": ["", "group/repo"]}]
        index = mod._build_lookup_index(catalog)
        assert index["repo"] == "Area"

    def test_adf_walker_handles_text_lists_and_other_nodes(self):
        assert mod._extract_adf_text([{"type": "text", "text": "one"}, {"type": "unknown"}]) == ["one"]
        assert mod._extract_adf_text("not-a-node") == []


class TestJiraAuditAndCli:
    @staticmethod
    def _issue(key, summary, components, labels, description):
        return SimpleNamespace(
            key=key,
            fields=SimpleNamespace(
                summary=summary,
                components=[SimpleNamespace(name=c) for c in components] if components is not None else None,
                labels=labels,
                description=description,
            ),
        )

    def test_audit_reports_updates_and_unmapped_names(self, monkeypatch):
        import jira_ops

        issues = {
            "issues": [
                {
                    "key": "RHOAIENG-1",
                    "summary": "x" * 100,
                    "components": [],
                    "labels": ["Exception-rule:odh-dashboard-rhel9"],
                    "description": None,
                },
                {
                    "key": "RHOAIENG-2",
                    "summary": "already",
                    "components": ["Dashboard"],
                    "labels": [],
                    "description": None,
                },
                {
                    "key": "RHOAIENG-3",
                    "summary": "unmapped",
                    "components": ["Existing"],
                    "labels": ["Exception-rule:unknown-rhel9"],
                    "description": None,
                },
            ]
        }
        monkeypatch.setattr(jira_ops, "search_issues", lambda *args, **kwargs: issues)
        result = mod.audit_jira_components(MOCK_CATALOG, jql="project = TEST")
        assert result[0]["needs_update"] is True
        assert result[0]["summary"] == "x" * 80
        assert result[1]["needs_update"] is False
        assert result[2]["unmapped_names"] == ["unknown-rhel9"]

    @pytest.mark.parametrize("rest_status, expected", [(204, True), (400, False)])
    def test_apply_rest(self, monkeypatch, rest_status, expected):
        import requests

        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        assert mod._apply_jira_components_rest("RHOAIENG-1", ["Dashboard"]) is False
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        captured = {}
        monkeypatch.setattr(
            requests,
            "put",
            lambda url, **kwargs: captured.update(url=url, kwargs=kwargs) or SimpleNamespace(status_code=rest_status),
        )
        assert mod._apply_jira_components_rest("RHOAIENG-1", ["Dashboard", "Serving"]) is expected
        assert captured["kwargs"]["auth"] == ("user@example.com", "token")

    def test_audit_fix_records_success_and_failure(self, monkeypatch):
        import jira_ops

        issues = {
            "issues": [
                {
                    "key": "RHOAIENG-1",
                    "summary": "summary",
                    "components": [],
                    "labels": ["Exception-rule:odh-dashboard-rhel9"],
                    "description": None,
                }
            ]
        }
        monkeypatch.setattr(jira_ops, "search_issues", lambda *a, **k: issues)
        outcomes = iter([True, False])
        monkeypatch.setattr(mod, "_apply_jira_components_rest", lambda *a: next(outcomes))
        first = mod.audit_jira_components(MOCK_CATALOG, fix=True)
        assert first[0]["updated"] is True
        second = mod.audit_jira_components(MOCK_CATALOG, fix=True)
        assert second[0]["updated"] is False
        assert second[0]["final_components"] == []

    def test_audit_rejects_incomplete_shared_search_result(self, monkeypatch):
        import jira_ops

        monkeypatch.setattr(
            jira_ops,
            "search_issues",
            lambda *a, **k: {"issues": [{"key": "RHOAIENG-1", "field_errors": ["labels unavailable"]}]},
        )
        with pytest.raises(jira_ops.JiraSearchError, match="labels unavailable"):
            mod.audit_jira_components(MOCK_CATALOG)

    def test_main_dispatches_all_commands(self, monkeypatch, capsys, tmp_path):
        monkeypatch.setattr(mod, "ensure_catalog_repo", lambda: {"ok": True, "path": "x", "error": None})
        monkeypatch.setattr(sys, "argv", ["component_catalog_ops.py", "ensure-repo"])
        assert mod.main() == 0
        assert '"ok": true' in capsys.readouterr().out

        monkeypatch.setattr(mod, "load_catalog", lambda: MOCK_CATALOG)
        monkeypatch.setattr(
            sys, "argv", ["component_catalog_ops.py", "resolve", "--components", "odh-dashboard-rhel9,unknown"]
        )
        assert mod.main() == 1
        assert "unknown" in capsys.readouterr().out

        monkeypatch.setattr(sys, "argv", ["component_catalog_ops.py", "list"])
        assert mod.main() == 0
        assert "Dashboard" in capsys.readouterr().out

        monkeypatch.setattr(mod, "audit_jira_components", lambda *args, **kwargs: [{"needs_update": True}])
        monkeypatch.setattr(sys, "argv", ["component_catalog_ops.py", "audit-jira-components"])
        assert mod.main() == 0
        assert "need updates" in capsys.readouterr().err

        monkeypatch.setattr(sys, "argv", ["component_catalog_ops.py", "audit-jira-components", "--fix"])
        assert mod.main() == 0
        assert capsys.readouterr().err == ""

        monkeypatch.setattr(sys, "argv", ["component_catalog_ops.py"])
        assert mod.main() == 1
        assert "usage:" in capsys.readouterr().out

    def test_module_entry_point(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["component_catalog_ops.py"])
        with pytest.raises(SystemExit, match="1"):
            runpy.run_path(mod.__file__, run_name="__main__")
        assert "usage:" in capsys.readouterr().out
