"""Tests for scripts/konflux_environment.py — environment loader."""

from __future__ import annotations

import os
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import konflux_environment


@pytest.fixture(autouse=True)
def _reset_loaded():
    """Reset the module-level _loaded flag between tests."""
    konflux_environment._loaded = False
    yield
    konflux_environment._loaded = False


class TestLoad:
    def test_idempotent(self):
        """Second call returns empty dict."""
        with patch.object(konflux_environment, "_load_dotenv"):
            with patch.object(konflux_environment, "_resolve_jira_email"):
                with patch.object(konflux_environment, "_derive_from_cluster_domain"):
                    konflux_environment.load()
                    result = konflux_environment.load()
        assert result == {}

    def test_calls_load_dotenv(self):
        with patch.object(konflux_environment, "_load_dotenv") as mock_dotenv:
            with patch.object(konflux_environment, "_resolve_jira_email"):
                with patch.object(konflux_environment, "_derive_from_cluster_domain"):
                    konflux_environment.load()
        mock_dotenv.assert_called_once()

    def test_calls_derive_from_cluster_domain(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "test-cluster.abc.p1")
        with patch.object(konflux_environment, "_load_dotenv"):
            with patch.object(konflux_environment, "_resolve_jira_email"):
                with patch.object(konflux_environment, "_derive_from_cluster_domain") as mock_derive:
                    konflux_environment.load()
        mock_derive.assert_called_once()


class TestBuildKonfluxUiUrl:
    def test_builds_url_with_public_suffix(self):
        assert konflux_environment.build_konflux_ui_url("test-cluster.abc.p1") == (
            "https://konflux-ui.apps.test-cluster.abc.p1.openshiftapps.com"
        )

    def test_does_not_duplicate_public_suffix(self):
        assert konflux_environment.build_konflux_ui_url(
            "test-cluster.abc.p1.openshiftapps.com", "/ns/rhoai-tenant"
        ) == "https://konflux-ui.apps.test-cluster.abc.p1.openshiftapps.com/ns/rhoai-tenant"

    def test_empty_domain_returns_empty_url(self):
        assert konflux_environment.build_konflux_ui_url("") == ""


class TestValidate:
    def test_passes_when_required_vars_set(self):
        with patch.dict(
            os.environ, {"GITLAB_HOST": "real-gitlab.corp.com", "KONFLUX_CLUSTER_DOMAIN": "stone-prod.abc.p1"}
        ):
            result = konflux_environment.validate()
        assert result.ok
        assert result.missing == []
        assert result.placeholders == []

    def test_fails_when_required_vars_missing(self):
        clean = {k: v for k, v in os.environ.items() if k not in ("GITLAB_HOST", "KONFLUX_CLUSTER_DOMAIN")}
        with patch.dict(os.environ, clean, clear=True):
            result = konflux_environment.validate()
        assert not result.ok
        assert "GITLAB_HOST" in result.missing

    def test_detects_placeholder_values(self):
        with patch.dict(os.environ, {"GITLAB_HOST": "test.example.com", "KONFLUX_CLUSTER_DOMAIN": "my.cluster.p1"}):
            result = konflux_environment.validate()
        assert not result.ok
        assert len(result.placeholders) == 2
        placeholder_vars = [p[0] for p in result.placeholders]
        assert "GITLAB_HOST" in placeholder_vars
        assert "KONFLUX_CLUSTER_DOMAIN" in placeholder_vars


class TestDeriveFromClusterDomain:
    def test_derives_tekton_domain(self, monkeypatch):
        for var in ("KONFLUX_CLUSTER_ID", "KONFLUX_INTERNAL_API", "TEKTON_RESULTS_API_DOMAIN"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "test-cluster.example.p1")

        populated: dict[str, str] = {}
        konflux_environment._derive_from_cluster_domain(populated)
        assert populated["TEKTON_RESULTS_API_DOMAIN"] == (
            "tekton-results-tekton-results.apps.test-cluster.example.p1.openshiftapps.com"
        )

    def test_derives_cluster_id(self, monkeypatch):
        for var in ("KONFLUX_CLUSTER_ID", "KONFLUX_INTERNAL_API", "TEKTON_RESULTS_API_DOMAIN"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "test-cluster.example.p1")

        populated: dict[str, str] = {}
        konflux_environment._derive_from_cluster_domain(populated)
        assert populated["KONFLUX_CLUSTER_ID"] == "test-cluster"

    def test_derives_internal_api(self, monkeypatch):
        for var in ("KONFLUX_CLUSTER_ID", "KONFLUX_INTERNAL_API", "TEKTON_RESULTS_API_DOMAIN"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "test-cluster.example.p1")

        populated: dict[str, str] = {}
        konflux_environment._derive_from_cluster_domain(populated)
        assert populated["KONFLUX_INTERNAL_API"] == "https://api.test-cluster.example.p1.openshiftapps.com:6443"

    def test_explicit_overrides_derived(self, monkeypatch):
        for var in ("KONFLUX_CLUSTER_ID", "KONFLUX_INTERNAL_API"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "test-cluster.example.p1")
        monkeypatch.setenv("TEKTON_RESULTS_API_DOMAIN", "custom-tekton.example.com")

        populated: dict[str, str] = {}
        konflux_environment._derive_from_cluster_domain(populated)
        assert "TEKTON_RESULTS_API_DOMAIN" not in populated
        assert os.environ["TEKTON_RESULTS_API_DOMAIN"] == "custom-tekton.example.com"


class TestDotenvAndDiscovery:
    def test_load_dotenv_parses_comments_quotes_and_skips_invalid_values(self, tmp_path, monkeypatch):
        dotenv = tmp_path / ".env"
        dotenv.write_text(
            "# comment\n"
            "PLAIN=value\n"
            "DOUBLE=\"quoted\"\n"
            "SINGLE='also quoted'\n"
            "NO_EQUALS\n"
            "EMPTY=\n"
            " =missing-key\n"
            "EXISTING=file-value\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("EXISTING", "environment-value")
        monkeypatch.setattr(konflux_environment, "_resolve_dotenv_path", lambda: dotenv)
        populated = {}
        konflux_environment._load_dotenv(populated)
        assert populated == {"PLAIN": "value", "DOUBLE": "quoted", "SINGLE": "also quoted"}
        assert os.environ["EXISTING"] == "environment-value"

    def test_load_dotenv_ignores_read_errors(self, monkeypatch):
        path = SimpleNamespace(is_file=lambda: True, read_text=lambda **_: (_ for _ in ()).throw(OSError("no read")))
        monkeypatch.setattr(konflux_environment, "_resolve_dotenv_path", lambda: path)
        konflux_environment._load_dotenv({})

    def test_append_to_dotenv_updates_empty_existing_key(self, tmp_path, monkeypatch):
        dotenv = tmp_path / ".env"
        dotenv.write_text("# comment\nEMPTY=\nOTHER=value\n", encoding="utf-8")
        monkeypatch.setattr(konflux_environment, "_resolve_dotenv_path", lambda: dotenv)
        konflux_environment._append_to_dotenv("EMPTY", "new")
        assert dotenv.read_text(encoding="utf-8") == "# comment\nEMPTY=new\nOTHER=value\n"

    def test_append_to_dotenv_appends_missing_key_and_preserves_existing(self, tmp_path, monkeypatch):
        dotenv = tmp_path / ".env"
        dotenv.write_text("EXISTING=value\n", encoding="utf-8")
        monkeypatch.setattr(konflux_environment, "_resolve_dotenv_path", lambda: dotenv)
        konflux_environment._append_to_dotenv("EXISTING", "ignored")
        konflux_environment._append_to_dotenv("NEW", "value")
        assert dotenv.read_text(encoding="utf-8") == "EXISTING=value\nNEW=value\n"

    def test_append_to_dotenv_handles_missing_file_and_write_error(self, tmp_path, monkeypatch):
        missing = tmp_path / "missing"
        monkeypatch.setattr(konflux_environment, "_resolve_dotenv_path", lambda: missing)
        konflux_environment._append_to_dotenv("KEY", "value")
        path = SimpleNamespace(
            is_file=lambda: True,
            read_text=lambda **_: "KEY=\n",
            write_text=lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("no write")),
        )
        monkeypatch.setattr(konflux_environment, "_resolve_dotenv_path", lambda: path)
        konflux_environment._append_to_dotenv("KEY", "value")

    def test_append_to_dotenv_skips_comments_and_malformed_lines(self, tmp_path, monkeypatch):
        dotenv = tmp_path / ".env"
        dotenv.write_text("# comment\nMALFORMED\nKEY=\n", encoding="utf-8")
        monkeypatch.setattr(konflux_environment, "_resolve_dotenv_path", lambda: dotenv)
        konflux_environment._append_to_dotenv("NEW", "value")
        assert dotenv.read_text(encoding="utf-8").endswith("NEW=value\n")

    def test_resolve_jira_email_short_circuits_without_token_or_with_email(self, monkeypatch):
        populated = {}
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        konflux_environment._resolve_jira_email(populated)
        monkeypatch.setenv("JIRA_EMAIL", "existing@example.com")
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        with patch.object(konflux_environment, "_verify_jira_email") as verify:
            konflux_environment._resolve_jira_email(populated)
        verify.assert_not_called()

    def test_resolve_jira_email_success_persists_confirmed_address(self, monkeypatch):
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setattr("getpass.getuser", lambda: "user")
        populated = {}
        with patch.object(konflux_environment, "_verify_jira_email", return_value="real@example.com") as verify:
            with patch.object(konflux_environment, "_append_to_dotenv") as append:
                konflux_environment._resolve_jira_email(populated)
        verify.assert_called_once_with("user@redhat.com", "token")
        append.assert_called_once_with("JIRA_EMAIL", "real@example.com")
        assert populated == {"JIRA_EMAIL": "real@example.com"}

    def test_resolve_jira_email_failure_prints_guidance(self, monkeypatch, capsys):
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setattr("getpass.getuser", lambda: "user")
        with patch.object(konflux_environment, "_verify_jira_email", return_value=None):
            konflux_environment._resolve_jira_email({})
        assert "Could not authenticate to Jira" in capsys.readouterr().err

    @pytest.mark.parametrize("result", ["emailAddress", "missing"])
    def test_verify_jira_email_success(self, result, monkeypatch):
        response = io.BytesIO(json.dumps({"emailAddress": "confirmed@example.com"} if result == "emailAddress" else {}).encode())
        response.status = 200
        response.__enter__ = lambda: response
        response.__exit__ = lambda *_: None
        with patch("urllib.request.urlopen", return_value=response):
            value = konflux_environment._verify_jira_email("user@example.com", "token")
        assert value == ("confirmed@example.com" if result == "emailAddress" else "user@example.com")

    @pytest.mark.parametrize("error", [Exception("http"), OSError("network")])
    def test_verify_jira_email_handles_network_errors(self, error):
        import urllib.error

        if isinstance(error, Exception) and not isinstance(error, OSError):
            error = urllib.error.HTTPError("url", 401, "bad", {}, None)
        with patch("urllib.request.urlopen", side_effect=error):
            assert konflux_environment._verify_jira_email("user", "token") is None

    def test_populate_from_discovery_sets_all_values_and_single_slug(self, monkeypatch):
        for key in (
            "KONFLUX_CLUSTER_DOMAIN", "KONFLUX_CONFORMA_POLICY_DIR", "KONFLUX_CONFORMA_POLICY_FILES",
            "KONFLUX_RPA_SUBPATH", "KONFLUX_SELF_SERVICE_FILES", "KONFLUX_APPLICATION_SLUG",
        ):
            monkeypatch.delenv(key, raising=False)
        ctx = SimpleNamespace(
            cluster=SimpleNamespace(cluster_domain="cluster.example"),
            conforma_policy_dir="policies", conforma_policy_files=["a.yaml", "b.yaml"],
            rpa_dir="rpa", self_service_files=["self.yaml"], rpa_subdirs=["app"],
        )
        populated = konflux_environment.populate_from_discovery(ctx)
        assert populated["KONFLUX_APPLICATION_SLUG"] == "app"
        assert os.environ["KONFLUX_CONFORMA_POLICY_FILES"] == "a.yaml,b.yaml"

    def test_populate_from_discovery_does_not_set_multiple_slug_or_overrides(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "existing")
        monkeypatch.setenv("KONFLUX_RPA_SUBPATH", "old")
        ctx = SimpleNamespace(
            cluster=SimpleNamespace(cluster_domain="new"), conforma_policy_dir="", conforma_policy_files=[],
            rpa_dir="new-rpa", self_service_files=[], rpa_subdirs=["a", "b"],
        )
        populated = {"prior": "value"}
        assert konflux_environment.populate_from_discovery(ctx, populated) == {"prior": "value"}

    def test_load_dotenv_skips_comment_without_equals_and_derivation_skips_empty_domain(self, tmp_path, monkeypatch):
        dotenv = tmp_path / ".env"
        dotenv.write_text("# comment\nNO_EQUALS\n", encoding="utf-8")
        monkeypatch.setattr(konflux_environment, "_resolve_dotenv_path", lambda: dotenv)
        konflux_environment._load_dotenv({})
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        konflux_environment._derive_from_cluster_domain({})

    def test_populate_from_discovery_does_not_create_slug_for_multiple_subdirectories(self, monkeypatch):
        monkeypatch.delenv("KONFLUX_APPLICATION_SLUG", raising=False)
        ctx = SimpleNamespace(
            cluster=SimpleNamespace(cluster_domain="cluster.example"), conforma_policy_dir="",
            conforma_policy_files=[], rpa_dir="", self_service_files=[], rpa_subdirs=["one", "two"],
        )
        result = konflux_environment.populate_from_discovery(ctx, {})
        assert "KONFLUX_APPLICATION_SLUG" not in result


class TestLoadAndCli:
    def test_load_skips_discovery_when_connectivity_is_unconfirmed(self, monkeypatch, capsys):
        monkeypatch.setenv("KONFLUX_TENANT", "tenant")
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        with patch.object(konflux_environment, "_load_dotenv"), patch.object(
            konflux_environment, "_resolve_jira_email"
        ), patch.object(konflux_environment, "_derive_from_cluster_domain"), patch.object(
            konflux_environment, "connectivity_confirmed", return_value=False
        ):
            assert konflux_environment.load() == {}
        assert "Skipping tenant discovery" in capsys.readouterr().err

    def test_load_discovers_and_handles_discovery_error(self, monkeypatch, capsys):
        monkeypatch.setenv("KONFLUX_TENANT", "tenant")
        monkeypatch.setenv("PREFERRED_KONFLUX_CLUSTER", "preferred")
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        discovery = SimpleNamespace(DiscoveryError=type("DiscoveryError", (Exception,), {}))
        discovery.discover = lambda *_args, **_kwargs: (_ for _ in ()).throw(discovery.DiscoveryError("bad"))
        with patch.object(konflux_environment, "_load_dotenv"), patch.object(
            konflux_environment, "_resolve_jira_email"), patch.object(konflux_environment, "_derive_from_cluster_domain"), patch.object(
            konflux_environment, "connectivity_confirmed", return_value=True
        ), patch.dict("sys.modules", {"konflux_tenant_env_discovery": discovery}):
            assert konflux_environment.load() == {}
        assert "discovery failed" in capsys.readouterr().err

    def test_load_reports_unexpected_discovery_error(self, monkeypatch, capsys):
        monkeypatch.setenv("KONFLUX_TENANT", "tenant")
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        discovery = SimpleNamespace(DiscoveryError=type("DiscoveryError", (Exception,), {}))
        discovery.discover = lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("bad"))
        with patch.object(konflux_environment, "_load_dotenv"), patch.object(
            konflux_environment, "_resolve_jira_email"), patch.object(konflux_environment, "_derive_from_cluster_domain"), patch.object(
            konflux_environment, "connectivity_confirmed", return_value=True
        ), patch.dict("sys.modules", {"konflux_tenant_env_discovery": discovery}):
            konflux_environment.load()
        assert "discovery error" in capsys.readouterr().err

    def test_load_populates_discovered_context(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_TENANT", "tenant")
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        discovery = SimpleNamespace(
            DiscoveryError=type("DiscoveryError", (Exception,), {}),
            discover=lambda tenant, preferred_cluster=None: SimpleNamespace(
                cluster=SimpleNamespace(cluster_domain="cluster.example"), conforma_policy_dir="policies",
                conforma_policy_files=[], rpa_dir="", self_service_files=[], rpa_subdirs=[],
            ),
        )
        with patch.object(konflux_environment, "_load_dotenv"), patch.object(
            konflux_environment, "_resolve_jira_email"), patch.object(konflux_environment, "_derive_from_cluster_domain"), patch.object(
            konflux_environment, "connectivity_confirmed", return_value=True
        ), patch.dict("sys.modules", {"konflux_tenant_env_discovery": discovery}):
            populated = konflux_environment.load()
        assert populated["KONFLUX_CLUSTER_DOMAIN"] == "cluster.example"

    @pytest.mark.parametrize(
        ("argv", "result", "expected"),
        [(["prog", "--validate"], konflux_environment.ValidationResult(True), 0),
         (["prog", "--validate"], konflux_environment.ValidationResult(False, missing=["GITLAB_HOST"]), 1),
         (["prog", "--validate"], konflux_environment.ValidationResult(False, placeholders=[("GITLAB_HOST", "x", "p")]), 2)],
    )
    def test_main_validate_modes(self, argv, result, expected, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", argv)
        with patch.object(konflux_environment, "load", return_value={}), patch.object(
            konflux_environment, "validate", return_value=result
        ):
            assert konflux_environment.main() == expected
        output = capsys.readouterr()
        if expected == 0:
            assert "All required" in output.out

    def test_main_check_connectivity_missing_or_placeholder_host(self, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["prog", "--check-connectivity"])
        monkeypatch.delenv("GITLAB_HOST", raising=False)
        with patch.object(konflux_environment, "load", return_value={}):
            assert konflux_environment.main() == 1
        assert "GITLAB_HOST is not set" in capsys.readouterr().err
        monkeypatch.setenv("GITLAB_HOST", "example.com")
        with patch.object(konflux_environment, "load", return_value={}):
            assert konflux_environment.main() == 2

    def test_main_display_mode_masks_and_truncates_values(self, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["prog"])
        monkeypatch.setenv("GITLAB_TOKEN", "secret-token")
        monkeypatch.setenv("JIRA_EMAIL", "a" * 60)
        with patch.object(konflux_environment, "load", return_value={"X": "y"}):
            assert konflux_environment.main() == 0
        output = capsys.readouterr().out
        assert "secr****" in output
        assert "..." in output

    def test_print_validation_failure_reports_both_categories(self):
        stream = io.StringIO()
        result = konflux_environment.ValidationResult(False, ["GITLAB_HOST"], [("KONFLUX_CLUSTER_DOMAIN", "x", "p")])
        konflux_environment.print_validation_failure(result, file=stream)
        assert "MISSING: GITLAB_HOST" in stream.getvalue()
        assert "PLACEHOLDER: KONFLUX_CLUSTER_DOMAIN=x" in stream.getvalue()

    @pytest.mark.parametrize(
        ("connection", "expected"),
        [
            (konflux_environment.ConnectivityResult(gitlab_dns=False, error_details={"dns": "dns failed"}), 3),
            (konflux_environment.ConnectivityResult(gitlab_dns=True, error_details={"https": "https failed"}), 4),
            (konflux_environment.ConnectivityResult(gitlab_dns=True, gitlab_https=True, gitlab_auth=None, error_details={"auth": "no token"}), 5),
            (konflux_environment.ConnectivityResult(gitlab_dns=True, gitlab_https=True, gitlab_auth=False, error_details={"auth": "bad token"}), 5),
            (konflux_environment.ConnectivityResult(gitlab_dns=True, gitlab_https=True, gitlab_auth=True, gitlab_project=False, error_details={"project": "denied"}), 6),
            (konflux_environment.ConnectivityResult(gitlab_dns=True, gitlab_https=True, gitlab_auth=True, gitlab_project=None), 0),
            (konflux_environment.ConnectivityResult(gitlab_dns=True, gitlab_https=True, gitlab_auth=True, gitlab_project=True), 0),
        ],
    )
    def test_main_connectivity_outcomes(self, connection, expected, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["prog", "--check-connectivity"])
        monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.com")
        with patch.object(konflux_environment, "load", return_value={}), patch.object(
            konflux_environment, "check_connectivity", return_value=connection
        ):
            assert konflux_environment.main() == expected
        output = capsys.readouterr()
        assert output.out or output.err

    @pytest.mark.parametrize(
        "connection",
        [
            konflux_environment.ConnectivityResult(gitlab_dns=True, gitlab_https=True, gitlab_auth=True, gitlab_project=True, konflux_reachable=True),
            konflux_environment.ConnectivityResult(gitlab_dns=True, gitlab_https=True, gitlab_auth=True, gitlab_project=True, konflux_reachable=False, error_details={"konflux": "cluster failed"}),
            konflux_environment.ConnectivityResult(gitlab_dns=True, gitlab_https=True, gitlab_auth=True, gitlab_project=True, konflux_reachable=None, error_details={"konflux": "cli missing"}),
            konflux_environment.ConnectivityResult(gitlab_dns=True, gitlab_https=True, gitlab_auth=True, gitlab_project=True, konflux_reachable=None),
        ],
    )
    def test_main_connectivity_konflux_messages(self, connection, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["prog", "--check-connectivity"])
        monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.com")
        with patch.object(konflux_environment, "load", return_value={}), patch.object(
            konflux_environment, "check_connectivity", return_value=connection
        ):
            assert konflux_environment.main() == 0
        output = capsys.readouterr()
        assert output.out or output.err

    def test_main_execution_guard_is_exercised(self, monkeypatch):
        import runpy

        monkeypatch.setattr("sys.argv", ["konflux_environment.py", "--validate"])
        monkeypatch.setenv("GITLAB_HOST", "real.corp.com")
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "cluster.abc.p1")
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_path(konflux_environment.__file__, run_name="__main__")
        assert exc_info.value.code == 0

    def test_main_display_skips_unset_and_short_masked_values(self, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["prog"])
        monkeypatch.setenv("GITLAB_TOKEN", "abc")
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        with patch.object(konflux_environment, "load", return_value={}):
            assert konflux_environment.main() == 0
        assert "****" in capsys.readouterr().out
