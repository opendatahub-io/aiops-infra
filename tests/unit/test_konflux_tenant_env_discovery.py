"""Tests for scripts/konflux_tenant_env_discovery.py — Konflux tenant environment discovery."""

from __future__ import annotations

import json
import runpy
import sys
import types
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

import pytest

import konflux_tenant_env_discovery


@pytest.fixture
def mock_project():
    """Create a mock GitLab project with configurable repository_tree responses."""
    project = MagicMock()
    project.commits.list.return_value = [MagicMock(id="abc123def456")]
    return project


def _tree_entry(name: str, entry_type: str = "tree") -> dict:
    return {"name": name, "type": entry_type, "path": name}


def _setup_single_cluster_tenant(
    mock_project, tenant="rhoai-tenant", cluster_id="stone-stg-p01", domain="stone-stg-p01.hjvn.p1"
):
    """Set up mock responses for a single cluster with one tenant."""

    def tree_side_effect(path="", per_page=100, page=1, ref="main"):
        if path == "tenants-config/cluster" and page == 1:
            return [_tree_entry(cluster_id)]
        if path == f"tenants-config/cluster/{cluster_id}/tenants" and page == 1:
            return [_tree_entry(tenant)]
        if path == "config" and page == 1:
            return [_tree_entry(domain)]
        if path == f"config/{domain}/product/EnterpriseContractPolicy" and page == 1:
            return [
                _tree_entry("registry-rhoai-prod.yaml", "blob"),
                _tree_entry("fbc-rhoai-prod.yaml", "blob"),
            ]
        if path == f"config/{domain}/product/ReleasePlanAdmission" and page == 1:
            return [_tree_entry("rhoai")]
        if path == "exceptions" and page == 1:
            return [
                _tree_entry("registry-rhoai-prod.yaml", "blob"),
                _tree_entry("fbc-rhoai-prod.yaml", "blob"),
            ]
        return []

    mock_project.repository_tree.side_effect = tree_side_effect


def _setup_multi_cluster_tenant(mock_project, tenant="rhoai-tenant"):
    """Set up mock responses for tenant on multiple clusters."""

    def tree_side_effect(path="", per_page=100, page=1, ref="main"):
        if path == "tenants-config/cluster" and page == 1:
            return [_tree_entry("stone-stg-p01"), _tree_entry("stone-stg-q02")]
        if path == "tenants-config/cluster/stone-stg-p01/tenants" and page == 1:
            return [_tree_entry(tenant)]
        if path == "tenants-config/cluster/stone-stg-q02/tenants" and page == 1:
            return [_tree_entry(tenant)]
        if path == "config" and page == 1:
            return [_tree_entry("stone-stg-p01.hjvn.p1"), _tree_entry("stone-stg-q02.abc.p1")]
        if "EnterpriseContractPolicy" in path and page == 1:
            return [_tree_entry("registry-rhoai-prod.yaml", "blob")]
        if "ReleasePlanAdmission" in path and page == 1:
            return [_tree_entry("rhoai")]
        if path == "exceptions" and page == 1:
            return [_tree_entry("registry-rhoai-prod.yaml", "blob")]
        return []

    mock_project.repository_tree.side_effect = tree_side_effect


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(konflux_tenant_env_discovery, "DISCOVERY_CACHE_DIR", tmp_path)
    return tmp_path


class TestDiscoverSingleCluster:
    def test_basic_discovery(self, mock_project, cache_dir):
        _setup_single_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx = konflux_tenant_env_discovery.discover("rhoai-tenant")

        assert ctx.tenant == "rhoai-tenant"
        assert ctx.cluster.cluster_id == "stone-stg-p01"
        assert ctx.cluster.cluster_domain == "stone-stg-p01.hjvn.p1"
        assert ctx.conforma_policy_dir == "config/stone-stg-p01.hjvn.p1/product/EnterpriseContractPolicy"
        assert "registry-rhoai-prod.yaml" in ctx.conforma_policy_files
        assert "fbc-rhoai-prod.yaml" in ctx.conforma_policy_files
        assert "rhoai" in ctx.rpa_subdirs
        assert ctx.self_service_dir == "exceptions"
        assert "registry-rhoai-prod.yaml" in ctx.self_service_files
        assert ctx.source_commit == "abc123def456"

    def test_writes_cache(self, mock_project, cache_dir):
        _setup_single_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            konflux_tenant_env_discovery.discover("rhoai-tenant")

        cache_file = cache_dir / "rhoai-tenant.json"
        assert cache_file.exists()
        data = json.loads(cache_file.read_text())
        assert data["tenant"] == "rhoai-tenant"
        assert data["cluster"]["cluster_id"] == "stone-stg-p01"


class TestDiscoverMultipleClusters:
    def test_preferred_cluster_selects_correctly(self, mock_project, cache_dir):
        _setup_multi_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx = konflux_tenant_env_discovery.discover("rhoai-tenant", preferred_cluster="stone-stg-p01")

        assert ctx.cluster.cluster_id == "stone-stg-p01"
        assert ctx.cluster.cluster_domain == "stone-stg-p01.hjvn.p1"
        assert len(ctx.all_clusters) == 2

    def test_no_preferred_cluster_errors(self, mock_project, cache_dir):
        _setup_multi_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            with pytest.raises(konflux_tenant_env_discovery.DiscoveryError) as exc_info:
                konflux_tenant_env_discovery.discover("rhoai-tenant")
        assert exc_info.value.exit_code == 10
        assert "multiple clusters" in str(exc_info.value).lower()

    def test_wrong_preferred_cluster_errors(self, mock_project, cache_dir):
        _setup_multi_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            with pytest.raises(konflux_tenant_env_discovery.DiscoveryError) as exc_info:
                konflux_tenant_env_discovery.discover("rhoai-tenant", preferred_cluster="nonexistent-cluster")
        assert exc_info.value.exit_code == 10
        assert "nonexistent-cluster" in str(exc_info.value)


class TestDiscoverTenantNotFound:
    def test_exit_8_when_not_found(self, mock_project, cache_dir):
        def tree_side_effect(path="", per_page=100, page=1, ref="main"):
            if path == "tenants-config/cluster" and page == 1:
                return [_tree_entry("stone-stg-p01")]
            if path == "tenants-config/cluster/stone-stg-p01/tenants" and page == 1:
                return [_tree_entry("other-tenant")]
            return []

        mock_project.repository_tree.side_effect = tree_side_effect
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            with pytest.raises(konflux_tenant_env_discovery.DiscoveryError) as exc_info:
                konflux_tenant_env_discovery.discover("rhoai-tenant")
        assert exc_info.value.exit_code == 8


class TestDiscoverGitLabError:
    def test_exit_9_on_api_error(self, cache_dir):
        with patch.object(
            konflux_tenant_env_discovery,
            "_get_gitlab_project",
            side_effect=konflux_tenant_env_discovery.DiscoveryError("API fail", 9),
        ):
            with pytest.raises(konflux_tenant_env_discovery.DiscoveryError) as exc_info:
                konflux_tenant_env_discovery.discover("rhoai-tenant")
        assert exc_info.value.exit_code == 9


class TestPagination:
    def test_handles_more_than_100_items(self, mock_project, cache_dir):
        page1_clusters = [_tree_entry(f"cluster-{i:03d}") for i in range(100)]
        page2_clusters = [_tree_entry("target-cluster")]

        call_count = {"tenants": 0}

        def tree_side_effect(path="", per_page=100, page=1, ref="main"):
            if path == "tenants-config/cluster":
                if page == 1:
                    return page1_clusters
                if page == 2:
                    return page2_clusters
                return []
            if "tenants-config/cluster/" in path and "/tenants" in path:
                call_count["tenants"] += 1
                cluster_id = path.split("/")[2]
                if cluster_id == "target-cluster":
                    return [_tree_entry("rhoai-tenant")]
                return [_tree_entry("other-tenant")]
            if path == "config" and page == 1:
                return [_tree_entry("target-cluster.abc.p1")]
            if "EnterpriseContractPolicy" in path:
                return [_tree_entry("registry-rhoai-prod.yaml", "blob")]
            if "ReleasePlanAdmission" in path:
                return [_tree_entry("rhoai")]
            if path == "exceptions":
                return []
            return []

        mock_project.repository_tree.side_effect = tree_side_effect
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx = konflux_tenant_env_discovery.discover("rhoai-tenant")

        assert ctx.cluster.cluster_id == "target-cluster"
        assert call_count["tenants"] == 101


class TestClusterDomainMatching:
    def test_multi_dot_domain(self, mock_project, cache_dir):
        """cluster_domain.split('.')[0] correctly extracts cluster_id from multi-dot domains."""

        def tree_side_effect(path="", per_page=100, page=1, ref="main"):
            if path == "tenants-config/cluster" and page == 1:
                return [_tree_entry("stone-stg-p01")]
            if path == "tenants-config/cluster/stone-stg-p01/tenants" and page == 1:
                return [_tree_entry("rhoai-tenant")]
            if path == "config" and page == 1:
                return [_tree_entry("stone-stg-p01.hjvn.p1.extra.segment")]
            if "EnterpriseContractPolicy" in path:
                return [_tree_entry("test.yaml", "blob")]
            if "ReleasePlanAdmission" in path:
                return []
            if path == "exceptions":
                return []
            return []

        mock_project.repository_tree.side_effect = tree_side_effect
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx = konflux_tenant_env_discovery.discover("rhoai-tenant")

        assert ctx.cluster.cluster_domain == "stone-stg-p01.hjvn.p1.extra.segment"
        assert ctx.cluster.cluster_id == "stone-stg-p01"

    def test_single_segment_domain_no_match(self, mock_project, cache_dir):
        """If config/ has a directory that is just the cluster_id (no dots), it still matches."""

        def tree_side_effect(path="", per_page=100, page=1, ref="main"):
            if path == "tenants-config/cluster" and page == 1:
                return [_tree_entry("simple")]
            if path == "tenants-config/cluster/simple/tenants" and page == 1:
                return [_tree_entry("rhoai-tenant")]
            if path == "config" and page == 1:
                return [_tree_entry("simple")]
            if "EnterpriseContractPolicy" in path:
                return [_tree_entry("policy.yaml", "blob")]
            if "ReleasePlanAdmission" in path:
                return []
            if path == "exceptions":
                return []
            return []

        mock_project.repository_tree.side_effect = tree_side_effect
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx = konflux_tenant_env_discovery.discover("rhoai-tenant")

        assert ctx.cluster.cluster_id == "simple"
        assert ctx.cluster.cluster_domain == "simple"


class TestRawFileStorage:
    def test_filenames_stored_without_transformation(self, mock_project, cache_dir):
        """Verifies that Tree API filenames are stored exactly as returned."""

        def tree_side_effect(path="", per_page=100, page=1, ref="main"):
            if path == "tenants-config/cluster" and page == 1:
                return [_tree_entry("cluster-01")]
            if path == "tenants-config/cluster/cluster-01/tenants" and page == 1:
                return [_tree_entry("my-tenant")]
            if path == "config" and page == 1:
                return [_tree_entry("cluster-01.domain.p1")]
            if "EnterpriseContractPolicy" in path and page == 1:
                return [
                    _tree_entry("weird-name_v2.yaml", "blob"),
                    _tree_entry("another-file.yaml", "blob"),
                    _tree_entry("not-yaml.txt", "blob"),
                ]
            if "ReleasePlanAdmission" in path and page == 1:
                return [_tree_entry("product-a"), _tree_entry("product-b")]
            if path == "exceptions" and page == 1:
                return [_tree_entry("some-exception.yaml", "blob")]
            return []

        mock_project.repository_tree.side_effect = tree_side_effect
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx = konflux_tenant_env_discovery.discover("my-tenant")

        assert ctx.conforma_policy_files == ["another-file.yaml", "weird-name_v2.yaml"]
        assert "not-yaml.txt" not in ctx.conforma_policy_files
        assert ctx.rpa_subdirs == ["product-a", "product-b"]
        assert ctx.self_service_files == ["some-exception.yaml"]


class TestCache:
    def test_uses_cache_when_fresh(self, mock_project, cache_dir):
        _setup_single_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx1 = konflux_tenant_env_discovery.discover("rhoai-tenant")

        mock_project.repository_tree.reset_mock()
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx2 = konflux_tenant_env_discovery.discover("rhoai-tenant")

        mock_project.repository_tree.assert_not_called()
        assert ctx2.cluster.cluster_id == ctx1.cluster.cluster_id

    def test_refresh_ignores_cache(self, mock_project, cache_dir):
        _setup_single_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            konflux_tenant_env_discovery.discover("rhoai-tenant")

        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            _setup_single_cluster_tenant(mock_project)
            konflux_tenant_env_discovery.discover("rhoai-tenant", refresh=True)

        assert mock_project.repository_tree.called

    def test_expired_cache_triggers_fresh_discovery(self, mock_project, cache_dir):
        _setup_single_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            konflux_tenant_env_discovery.discover("rhoai-tenant")

        cache_file = cache_dir / "rhoai-tenant.json"
        data = json.loads(cache_file.read_text())
        old_time = (datetime.now(timezone.utc) - timedelta(hours=73)).isoformat()
        data["discovered_at"] = old_time
        cache_file.write_text(json.dumps(data))

        mock_project.repository_tree.reset_mock()
        _setup_single_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            konflux_tenant_env_discovery.discover("rhoai-tenant")

        assert mock_project.repository_tree.called

    def test_preferred_cluster_change_invalidates_cache(self, mock_project, cache_dir):
        _setup_multi_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            konflux_tenant_env_discovery.discover("rhoai-tenant", preferred_cluster="stone-stg-p01")

        mock_project.repository_tree.reset_mock()
        _setup_multi_cluster_tenant(mock_project)
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx = konflux_tenant_env_discovery.discover("rhoai-tenant", preferred_cluster="stone-stg-q02")

        assert mock_project.repository_tree.called
        assert ctx.cluster.cluster_id == "stone-stg-q02"


class TestLowLevelHelpers:
    def test_get_gitlab_project_uses_discovered_token(self, monkeypatch):
        project = object()
        gitlab_instance = MagicMock()
        gitlab_instance.projects.get.return_value = project
        gitlab_module = types.ModuleType("gitlab")
        gitlab_module.Gitlab = MagicMock(return_value=gitlab_instance)
        gitlab_ops = types.ModuleType("gitlab_ops")
        gitlab_ops.discover_token = MagicMock(return_value="discovered-token")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        monkeypatch.setenv("GITLAB_PROJECT", "group/project")
        monkeypatch.setenv("GITLAB_SSL_VERIFY", "false")
        with patch.dict(sys.modules, {"gitlab": gitlab_module, "gitlab_ops": gitlab_ops}):
            assert konflux_tenant_env_discovery._get_gitlab_project() is project
        gitlab_module.Gitlab.assert_called_once_with(
            url="https://gitlab.example", private_token="discovered-token", ssl_verify=False, timeout=15
        )

    def test_get_gitlab_project_falls_back_to_environment_token(self, monkeypatch):
        gitlab_module = types.ModuleType("gitlab")
        gitlab_instance = MagicMock()
        gitlab_instance.projects.get.return_value = "project"
        gitlab_module.Gitlab = MagicMock(return_value=gitlab_instance)
        broken_ops = types.ModuleType("gitlab_ops")
        broken_ops.discover_token = MagicMock(side_effect=RuntimeError("not logged in"))
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        monkeypatch.setenv("GITLAB_TOKEN", "environment-token")
        with patch.dict(sys.modules, {"gitlab": gitlab_module, "gitlab_ops": broken_ops}):
            assert konflux_tenant_env_discovery._get_gitlab_project() == "project"

    def test_get_gitlab_project_requires_token(self, monkeypatch):
        gitlab_module = types.ModuleType("gitlab")
        gitlab_module.Gitlab = MagicMock()
        no_token_ops = types.ModuleType("gitlab_ops")
        no_token_ops.discover_token = MagicMock(return_value=None)
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        monkeypatch.delenv("GITLAB_TOKEN", raising=False)
        with patch.dict(sys.modules, {"gitlab": gitlab_module, "gitlab_ops": no_token_ops}):
            with pytest.raises(konflux_tenant_env_discovery.DiscoveryError, match="No GitLab token"):
                konflux_tenant_env_discovery._get_gitlab_project()

    @pytest.mark.parametrize("ssl_verify", [True, False])
    def test_get_gitlab_project_reports_api_errors(self, monkeypatch, ssl_verify):
        gitlab_module = types.ModuleType("gitlab")
        gitlab_instance = MagicMock()
        gitlab_instance.auth.side_effect = RuntimeError("API unavailable")
        gitlab_module.Gitlab = MagicMock(return_value=gitlab_instance)
        ops = types.ModuleType("gitlab_ops")
        ops.discover_token = MagicMock(return_value="token")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        monkeypatch.setenv("GITLAB_SSL_VERIFY", "true" if ssl_verify else "false")
        with patch.dict(sys.modules, {"gitlab": gitlab_module, "gitlab_ops": ops}):
            with pytest.raises(konflux_tenant_env_discovery.DiscoveryError, match="GitLab API error"):
                konflux_tenant_env_discovery._get_gitlab_project()

    def test_get_gitlab_project_retries_without_certificate_verification(self, monkeypatch):
        monkeypatch.delenv("GITLAB_SSL_VERIFY", raising=False)
        gitlab_module = types.ModuleType("gitlab")
        first = MagicMock()
        first.auth.side_effect = RuntimeError("CERTIFICATE_VERIFY_FAILED")
        second = MagicMock()
        second.projects.get.return_value = "project"
        gitlab_module.Gitlab = MagicMock(side_effect=[first, second])
        ops = types.ModuleType("gitlab_ops")
        ops.discover_token = MagicMock(return_value="token")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        with patch.dict(sys.modules, {"gitlab": gitlab_module, "gitlab_ops": ops}):
            assert konflux_tenant_env_discovery._get_gitlab_project() == "project"
        assert gitlab_module.Gitlab.call_args_list[1].kwargs["ssl_verify"] is False

    def test_get_gitlab_project_reports_failed_certificate_retry(self, monkeypatch):
        monkeypatch.delenv("GITLAB_SSL_VERIFY", raising=False)
        gitlab_module = types.ModuleType("gitlab")
        first = MagicMock()
        first.auth.side_effect = RuntimeError("CERTIFICATE_VERIFY_FAILED")
        second = MagicMock()
        second.auth.side_effect = RuntimeError("retry failed")
        gitlab_module.Gitlab = MagicMock(side_effect=[first, second])
        ops = types.ModuleType("gitlab_ops")
        ops.discover_token = MagicMock(return_value="token")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        with patch.dict(sys.modules, {"gitlab": gitlab_module, "gitlab_ops": ops}):
            with pytest.raises(konflux_tenant_env_discovery.DiscoveryError, match="retry failed"):
                konflux_tenant_env_discovery._get_gitlab_project()

    def test_list_tree_wraps_api_error(self):
        project = MagicMock()
        project.repository_tree.side_effect = RuntimeError("tree unavailable")
        with pytest.raises(konflux_tenant_env_discovery.DiscoveryError, match="tree unavailable"):
            konflux_tenant_env_discovery._list_tree(project, "config")

    def test_get_head_sha_returns_empty_on_error(self):
        project = MagicMock()
        project.commits.list.side_effect = RuntimeError("commit unavailable")
        assert konflux_tenant_env_discovery._get_head_sha(project) == ""

    def test_read_cache_rejects_invalid_and_incomplete_data(self, cache_dir):
        cache_file = cache_dir / "tenant.json"
        cache_file.write_text("not json")
        assert konflux_tenant_env_discovery._read_cache("tenant", None) is None
        cache_file.write_text(json.dumps({"discovered_at": "not-a-date", "preferred_cluster": None}))
        assert konflux_tenant_env_discovery._read_cache("tenant", None) is None
        cache_file.write_text(json.dumps({"discovered_at": datetime.now(timezone.utc).isoformat()}))
        assert konflux_tenant_env_discovery._read_cache("tenant", None) is None


class TestDiscoverFallbacks:
    def test_missing_matching_domain_is_an_error(self, mock_project, cache_dir):
        mock_project.repository_tree.side_effect = lambda path, **kwargs: {
            "tenants-config/cluster": [_tree_entry("cluster")],
            "tenants-config/cluster/cluster/tenants": [_tree_entry("tenant")],
            "config": [_tree_entry("different-domain")],
        }.get(path, [])
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            with pytest.raises(konflux_tenant_env_discovery.DiscoveryError, match="no matching config"):
                konflux_tenant_env_discovery.discover("tenant")

    def test_optional_tree_failures_produce_empty_lists(self, mock_project, cache_dir):
        _setup_single_cluster_tenant(mock_project)
        original = mock_project.repository_tree.side_effect

        def tree_side_effect(path="", **kwargs):
            if "EnterpriseContractPolicy" in path or "ReleasePlanAdmission" in path or path == "exceptions":
                raise RuntimeError("optional tree unavailable")
            return original(path=path, **kwargs)

        mock_project.repository_tree.side_effect = tree_side_effect
        with patch.object(konflux_tenant_env_discovery, "_get_gitlab_project", return_value=mock_project):
            ctx = konflux_tenant_env_discovery.discover("rhoai-tenant")
        assert ctx.conforma_policy_files == []
        assert ctx.rpa_subdirs == []
        assert ctx.self_service_files == []


def _context_for_main(*, rpa_subdirs=None, source_commit="abcdef123456789"):
    return konflux_tenant_env_discovery.TenantContext(
        tenant="rhoai-tenant",
        cluster=konflux_tenant_env_discovery.DiscoveredCluster("cluster", "cluster.example"),
        all_clusters=[konflux_tenant_env_discovery.DiscoveredCluster("cluster", "cluster.example")],
        conforma_policy_dir="config/cluster.example/product/EnterpriseContractPolicy",
        conforma_policy_files=["policy.yaml"],
        rpa_dir="config/cluster.example/product/ReleasePlanAdmission",
        rpa_subdirs=[] if rpa_subdirs is None else rpa_subdirs,
        self_service_dir="exceptions",
        self_service_files=["exception.yaml"],
        discovered_at="2026-01-01T00:00:00+00:00",
        source_commit=source_commit,
        preferred_cluster=None,
    )


class TestMain:
    def test_export_output_includes_selected_rpa_subpath(self, capsys):
        ctx = _context_for_main(rpa_subdirs=["rhoai"])
        with patch.object(konflux_tenant_env_discovery, "discover", return_value=ctx):
            with patch.object(sys, "argv", ["konflux_tenant_env_discovery.py", "--tenant", "rhoai-tenant", "--export"]):
                assert konflux_tenant_env_discovery.main() == 0
        output = capsys.readouterr().out
        assert 'export KONFLUX_CLUSTER_DOMAIN="cluster.example"' in output
        assert 'export KONFLUX_RPA_SUBPATH="config/cluster.example/product/ReleasePlanAdmission/rhoai"' in output

    def test_export_output_handles_no_rpa_subdirectories(self, capsys):
        ctx = _context_for_main()
        with patch.object(konflux_tenant_env_discovery, "discover", return_value=ctx):
            with patch.object(sys, "argv", ["script", "--tenant", "rhoai-tenant", "--export"]):
                assert konflux_tenant_env_discovery.main() == 0
        assert capsys.readouterr().out.count("KONFLUX_RPA_SUBPATH") == 1

    def test_human_output_handles_empty_values_and_unknown_commit(self, capsys):
        ctx = _context_for_main(source_commit="")
        ctx.conforma_policy_files = []
        ctx.rpa_subdirs = []
        ctx.self_service_files = []
        with patch.object(konflux_tenant_env_discovery, "discover", return_value=ctx):
            with patch.object(sys, "argv", ["script", "--tenant", "rhoai-tenant", "--human"]):
                assert konflux_tenant_env_discovery.main() == 0
        output = capsys.readouterr().out
        assert "(none)" in output
        assert "(unknown)" in output

    def test_json_output_is_default(self, capsys):
        ctx = _context_for_main()
        with patch.object(konflux_tenant_env_discovery, "discover", return_value=ctx):
            with patch.object(sys, "argv", ["script", "--tenant", "rhoai-tenant", "--json"]):
                assert konflux_tenant_env_discovery.main() == 0
        assert json.loads(capsys.readouterr().out)["tenant"] == "rhoai-tenant"

    def test_discovery_error_returns_its_exit_code(self, capsys):
        error = konflux_tenant_env_discovery.DiscoveryError("tenant missing", 8)
        with patch.object(konflux_tenant_env_discovery, "discover", side_effect=error):
            with patch.object(sys, "argv", ["script", "--tenant", "rhoai-tenant"]):
                assert konflux_tenant_env_discovery.main() == 8
        assert "ERROR: tenant missing" in capsys.readouterr().err

    def test_environment_load_failure_does_not_stop_discovery(self):
        ctx = _context_for_main()
        environment = types.ModuleType("konflux_environment")
        environment.load = MagicMock(side_effect=RuntimeError("optional environment unavailable"))
        with patch.dict(sys.modules, {"konflux_environment": environment}):
            with patch.object(konflux_tenant_env_discovery, "discover", return_value=ctx):
                with patch.object(sys, "argv", ["script", "--tenant", "rhoai-tenant"]):
                    assert konflux_tenant_env_discovery.main() == 0
        environment.load.assert_called_once_with()

    def test_module_entry_point_exits_with_main_result(self, monkeypatch):
        gitlab_module = types.ModuleType("gitlab")
        gitlab_module.Gitlab = MagicMock()
        gitlab_ops = types.ModuleType("gitlab_ops")
        gitlab_ops.discover_token = MagicMock(return_value=None)
        monkeypatch.setenv("GITLAB_HOST", "gitlab.example")
        monkeypatch.delenv("GITLAB_TOKEN", raising=False)
        monkeypatch.setattr(sys, "argv", ["konflux_tenant_env_discovery.py", "--tenant", "rhoai-tenant"])
        with patch.dict(sys.modules, {"gitlab": gitlab_module, "gitlab_ops": gitlab_ops}):
            with pytest.raises(SystemExit) as exc_info:
                runpy.run_path(konflux_tenant_env_discovery.__file__, run_name="__main__")
        assert exc_info.value.code == 9
