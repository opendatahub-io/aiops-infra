"""Tests for conforma-analyze validate_guide_links.py."""

from __future__ import annotations

import sys
import runpy
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests as requests_lib
import yaml

import conforma_context_ops
import validate_guide_links as mod


# ---------------------------------------------------------------------------
# Link extraction tests
# ---------------------------------------------------------------------------


class TestExtractMarkdownLinks:
    def test_extracts_standard_links(self):
        content = "See [docs](https://example.com/docs) and [guide](https://example.com/guide)."
        links = mod.extract_markdown_links(content)
        assert links == [
            ("docs", "https://example.com/docs"),
            ("guide", "https://example.com/guide"),
        ]

    def test_deduplicates_urls(self):
        content = "[a](https://example.com) and [b](https://example.com)"
        links = mod.extract_markdown_links(content)
        assert len(links) == 1
        assert links[0][1] == "https://example.com"

    def test_ignores_image_links(self):
        content = "![alt](https://example.com/image.png) but [link](https://example.com)"
        links = mod.extract_markdown_links(content)
        assert len(links) == 1
        assert links[0][0] == "link"

    def test_extracts_anchor_links(self):
        content = "See [`rule`](#violation-hermetic_task-hermetic) for details."
        links = mod.extract_markdown_links(content)
        assert links == [("`rule`", "#violation-hermetic_task-hermetic")]

    def test_empty_content(self):
        assert mod.extract_markdown_links("") == []

    def test_no_links(self):
        assert mod.extract_markdown_links("Just plain text.") == []

    def test_mixed_link_types(self):
        content = (
            "[github](https://github.com/org/repo) "
            "[anchor](#summary) "
            "[gitlab](https://gitlab.example.com/merge_requests/1)"
        )
        links = mod.extract_markdown_links(content)
        assert len(links) == 3

    def test_extracts_html_a_href_links(self):
        content = '<a href="https://example.com/page" target="_blank">page</a>'
        links = mod.extract_markdown_links(content)
        assert len(links) == 1
        assert links[0] == ("page", "https://example.com/page")

    def test_deduplicates_across_markdown_and_html(self):
        content = '[link](https://example.com) and <a href="https://example.com" target="_blank">link</a>'
        links = mod.extract_markdown_links(content)
        assert len(links) == 1

    def test_extracts_both_markdown_and_html_links(self):
        content = '[md](https://md.example.com) <a href="https://html.example.com" target="_blank">html</a>'
        links = mod.extract_markdown_links(content)
        assert len(links) == 2
        urls = {u for _, u in links}
        assert "https://md.example.com" in urls
        assert "https://html.example.com" in urls


# ---------------------------------------------------------------------------
# Anchor collection tests
# ---------------------------------------------------------------------------


class TestCollectDocumentAnchors:
    def test_collects_html_anchor_ids(self):
        content = '<a id="violation-hermetic_task-hermetic"></a>'
        anchors = mod._collect_document_anchors(content)
        assert "violation-hermetic_task-hermetic" in anchors

    def test_collects_heading_anchors(self):
        content = "## Executive Summary\n\nSome text.\n\n### Resolution Guide"
        anchors = mod._collect_document_anchors(content)
        assert "executive-summary" in anchors
        assert "resolution-guide" in anchors

    def test_strips_inline_code_from_headings(self):
        content = "### 1. `hermetic_task.hermetic` — 5 components"
        anchors = mod._collect_document_anchors(content)
        assert "1-hermetictaskhermetic-5-components" in anchors

    def test_strips_links_from_headings(self):
        content = "## [Source CSV](https://example.com) Report"
        anchors = mod._collect_document_anchors(content)
        assert "source-csv-report" in anchors

    def test_empty_content(self):
        assert mod._collect_document_anchors("") == set()


# ---------------------------------------------------------------------------
# Auth header routing tests
# ---------------------------------------------------------------------------


class TestAuthHeadersForUrl:
    def test_github_url_gets_github_token(self):
        with patch.object(mod, "_get_github_token", return_value="gh-tok"):
            headers = mod._auth_headers_for_url("https://github.com/org/repo")
        assert headers == {"Authorization": "token gh-tok"}

    def test_gitlab_url_gets_gitlab_token(self):
        with patch.object(mod, "_get_gitlab_token", return_value="gl-tok"):
            headers = mod._auth_headers_for_url("https://gitlab.corp.internal/project")
        assert headers == {"PRIVATE-TOKEN": "gl-tok"}

    def test_unknown_host_gets_no_auth(self):
        headers = mod._auth_headers_for_url("https://example.com/page")
        assert headers == {}

    def test_no_github_token_returns_empty(self):
        with patch.object(mod, "_get_github_token", return_value=""):
            headers = mod._auth_headers_for_url("https://github.com/org/repo")
        assert headers == {}

    def test_redhat_url_without_gitlab_token_returns_empty(self):
        with patch.object(mod, "_get_gitlab_token", return_value=""):
            headers = mod._auth_headers_for_url("https://console.redhat.com/page")
        assert headers == {}


class TestGitlabTokenDiscovery:
    def test_uses_environment_token(self, monkeypatch):
        monkeypatch.setenv("GITLAB_TOKEN", "  env-token  ")
        assert mod._get_gitlab_token() == "env-token"

    def test_discovers_token_from_gitlab_ops(self, monkeypatch):
        monkeypatch.delenv("GITLAB_TOKEN", raising=False)
        fake_gitlab_ops = SimpleNamespace(discover_token=lambda: "discovered-token")
        with patch.dict(sys.modules, {"gitlab_ops": fake_gitlab_ops}):
            assert mod._get_gitlab_token() == "discovered-token"

    def test_returns_empty_when_discovery_fails(self, monkeypatch):
        monkeypatch.delenv("GITLAB_TOKEN", raising=False)
        fake_gitlab_ops = SimpleNamespace(discover_token=MagicMock(side_effect=RuntimeError("unavailable")))
        with patch.dict(sys.modules, {"gitlab_ops": fake_gitlab_ops}):
            assert mod._get_gitlab_token() == ""


# ---------------------------------------------------------------------------
# Single link check tests
# ---------------------------------------------------------------------------


class TestCheckSingleLink:
    def test_head_200_ok(self):
        resp = MagicMock(status_code=200)
        with patch.object(mod.requests, "head", return_value=resp):
            result = mod._check_single_link("https://example.com")
        assert result.ok is True
        assert result.status_code == 200

    def test_head_404_broken(self):
        resp = MagicMock(status_code=404)
        with patch.object(mod.requests, "head", return_value=resp):
            result = mod._check_single_link("https://example.com/missing")
        assert result.ok is False
        assert result.status_code == 404

    def test_head_405_falls_back_to_get(self):
        head_resp = MagicMock(status_code=405)
        get_resp = MagicMock(status_code=200)
        with (
            patch.object(mod.requests, "head", return_value=head_resp),
            patch.object(mod.requests, "get", return_value=get_resp),
        ):
            result = mod._check_single_link("https://example.com")
        assert result.ok is True

    def test_connection_error(self):
        with patch.object(mod.requests, "head", side_effect=requests_lib.ConnectionError):
            result = mod._check_single_link("https://unreachable.invalid")
        assert result.ok is False
        assert result.reason == "Connection failed"

    def test_timeout(self):
        with patch.object(mod.requests, "head", side_effect=requests_lib.Timeout):
            result = mod._check_single_link("https://slow.example.com")
        assert result.ok is False
        assert result.reason == "Timeout"

    def test_request_exception_is_reported(self):
        with patch.object(mod.requests, "head", side_effect=requests_lib.RequestException("bad request")):
            result = mod._check_single_link("https://example.com/error")
        assert result.ok is False
        assert result.reason == "bad request"

    def test_all_request_methods_failed_after_head_405(self):
        response = MagicMock(status_code=405)
        with (
            patch.object(mod.requests, "head", return_value=response),
            patch.object(mod.requests, "get", new=mod.requests.head),
        ):
            result = mod._check_single_link("https://example.com/method")
        assert result.ok is False
        assert result.reason == "All request methods failed"


# ---------------------------------------------------------------------------
# Full guide validation tests
# ---------------------------------------------------------------------------


class TestValidateGuideLinks:
    def test_all_links_valid(self):
        content = '## Summary <a id="summary"></a>\n\n[section](#summary)\n[example](https://example.com)\n'
        resp = MagicMock(status_code=200)
        with patch.object(mod.requests, "head", return_value=resp):
            report = mod.validate_guide_links(content)
        assert report["all_ok"] is True
        assert report["total"] == 2
        assert report["external_checked"] == 1
        assert report["anchor_checked"] == 1
        assert report["broken"] == []

    def test_broken_anchor(self):
        content = "[missing](#nonexistent-anchor)\n"
        report = mod.validate_guide_links(content)
        assert report["all_ok"] is False
        assert len(report["broken"]) == 1
        assert report["broken"][0]["url"] == "#nonexistent-anchor"
        assert "Anchor target not found" in report["broken"][0]["reason"]

    def test_broken_external_link(self):
        content = "[broken](https://example.com/404)\n"
        resp = MagicMock(status_code=404)
        with patch.object(mod.requests, "head", return_value=resp):
            report = mod.validate_guide_links(content)
        assert report["all_ok"] is False
        assert len(report["broken"]) == 1
        assert report["broken"][0]["status_code"] == 404

    def test_no_links_is_ok(self):
        report = mod.validate_guide_links("Just text, no links.")
        assert report["all_ok"] is True
        assert report["total"] == 0

    def test_ignores_non_http_non_anchor_urls_and_accepts_existing_heading(self):
        content = "## Summary\n\n[local](./guide.md) [summary](#summary)"
        report = mod.validate_guide_links(content)
        assert report["all_ok"] is True
        assert report["total"] == 2
        assert report["external_checked"] == 0
        assert report["anchor_checked"] == 1

    def test_mixed_broken_and_valid(self):
        content = (
            '## Heading <a id="exists"></a>\n\n'
            "[ok](#exists)\n"
            "[bad](#missing)\n"
            "[github](https://github.com/org/repo)\n"
            "[dead](https://example.com/gone)\n"
        )
        ok_resp = MagicMock(status_code=200)
        not_found_resp = MagicMock(status_code=404)

        def mock_head(url, **kwargs):
            if "gone" in url:
                return not_found_resp
            return ok_resp

        with patch.object(mod.requests, "head", side_effect=mock_head):
            report = mod.validate_guide_links(content)

        assert report["all_ok"] is False
        assert len(report["broken"]) == 2
        urls = {b["url"] for b in report["broken"]}
        assert "#missing" in urls
        assert "https://example.com/gone" in urls


# ---------------------------------------------------------------------------
# find_latest_guide tests
# ---------------------------------------------------------------------------


class TestFindLatestGuide:
    def test_finds_latest_by_mtime(self, tmp_path):
        old_dir = tmp_path / "20260601-100000"
        old_dir.mkdir()
        old_guide = old_dir / "conforma-resolution-guide.md"
        old_guide.write_text("old", encoding="utf-8")

        new_dir = tmp_path / "20260602-100000"
        new_dir.mkdir()
        new_guide = new_dir / "conforma-resolution-guide.md"
        new_guide.write_text("new", encoding="utf-8")

        result = mod.find_latest_guide(str(tmp_path))
        assert result is not None
        assert "20260602" in result

    def test_returns_none_when_empty(self, tmp_path):
        assert mod.find_latest_guide(str(tmp_path)) is None

    def test_returns_none_for_missing_dir(self):
        assert mod.find_latest_guide("/nonexistent/path") is None


class TestContextIntegration:
    """Tests for context-based parameter discovery in main()."""

    def _setup_run_with_guide(self, tmp_path):
        """Create a run directory with context.yaml and a guide file."""
        run_dir = tmp_path / "20260703-120000"
        run_dir.mkdir()

        guide = run_dir / "conforma-resolution-guide.md"
        guide.write_text("# Guide\n\nNo links here.", encoding="utf-8")

        context = {
            "application": {"release": "rhoai-3.5-ea.2"},
            "environment": "prod",
            "run": {"run_dir": conforma_context_ops.contract_home(run_dir)},
            "steps": {
                "resolution_guide": {
                    "status": "completed",
                    "guide_file": "conforma-resolution-guide.md",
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

    def test_reads_guide_from_context(self, tmp_path, monkeypatch):
        """Zero-arg invocation discovers guide file from context."""
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py"])

        with patch.object(mod.requests, "head", return_value=MagicMock(status_code=200)):
            rc = mod.main()
        assert rc == 0

    def test_cli_overrides_context(self, tmp_path, monkeypatch):
        """Explicit --guide-file overrides context."""
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        guide = tmp_path / "other-guide.md"
        guide.write_text("# Other\n\nPlain text.", encoding="utf-8")
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--guide-file", str(guide)])

        rc = mod.main()
        assert rc == 0

    def test_explicit_run_dir(self, tmp_path, monkeypatch):
        """--run-dir works without symlink."""
        run_dir, _ = self._setup_run_with_guide(tmp_path)
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--run-dir", str(run_dir)])

        with patch.object(mod.requests, "head", return_value=MagicMock(status_code=200)):
            rc = mod.main()
        assert rc == 0

    def test_no_context_requires_explicit_args(self, tmp_path, monkeypatch, capsys):
        """Without context and without --guide-file/--latest, main() exits with error."""
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py"])

        rc = mod.main()
        assert rc == 1
        captured = capsys.readouterr()
        assert "required" in captured.out.lower()

    def test_latest_uses_explicit_work_dir_and_reports_missing_guide(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--latest", "--work-dir", str(tmp_path)])

        rc = mod.main()

        assert rc == 0
        assert "No resolution guide found" in capsys.readouterr().out

    def test_latest_validates_the_latest_guide_from_explicit_work_dir(self, tmp_path, monkeypatch):
        work_dir = tmp_path / "work"
        run_dir = work_dir / "run"
        run_dir.mkdir(parents=True)
        (run_dir / "conforma-resolution-guide.md").write_text("# Guide\n", encoding="utf-8")
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--latest", "--work-dir", str(work_dir)])

        assert mod.main() == 0

    def test_latest_uses_found_guide_file(self, tmp_path, monkeypatch):
        guide = tmp_path / "latest-guide.md"
        guide.write_text("# Latest\n\nNo links here.", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--latest", "--work-dir", str(tmp_path)])
        with patch.object(mod, "find_latest_guide", return_value=str(guide)):
            assert mod.main() == 0

    def test_latest_uses_context_work_dir(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--latest"])

        with patch.object(mod.requests, "head", return_value=MagicMock(status_code=200)):
            rc = mod.main()

        assert rc == 0

    def test_latest_without_context_uses_default_work_dir(self, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--latest"])
        with (
            patch.object(mod.conforma_context_ops, "discover_run_dir", side_effect=FileNotFoundError),
            patch.object(mod, "find_latest_guide", return_value=None) as find_latest,
        ):
            rc = mod.main()

        assert rc == 0
        find_latest.assert_called_once()
        assert "No resolution guide found" in capsys.readouterr().out

    def test_missing_explicit_guide_file_returns_error(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        missing = tmp_path / "missing-guide.md"
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--guide-file", str(missing)])

        rc = mod.main()

        assert rc == 1
        assert "Guide file not found" in capsys.readouterr().out

    def test_run_dir_with_missing_context_guide_returns_error(self, tmp_path, monkeypatch, capsys):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        (run_dir / "context.yaml").write_text("application: {}\n", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--run-dir", str(run_dir)])

        rc = mod.main()

        assert rc == 1
        assert "No guide_file in context" in capsys.readouterr().out

    def test_context_guide_path_is_used_when_canonical_file_is_absent(self, tmp_path, monkeypatch):
        run_dir, _ = self._setup_run_with_guide(tmp_path)
        canonical = run_dir / "conforma-resolution-guide.md"
        canonical.unlink()
        alternate = run_dir / "alternate-guide.md"
        alternate.write_text("# Alternate\n\nNo links here.", encoding="utf-8")
        context = {"steps": {"resolution_guide": {"guide_file": alternate.name}}}

        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--run-dir", str(run_dir)])
        with (
            patch.object(mod.conforma_context_ops, "load", return_value=context),
            patch.object(mod.conforma_context_ops, "get", return_value=alternate.name),
        ):
            assert mod.main() == 0

    def test_run_dir_without_context_returns_error(self, tmp_path, monkeypatch, capsys):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py"])
        with (
            patch.object(mod.conforma_context_ops, "discover_run_dir", return_value=run_dir),
            patch.object(mod.conforma_context_ops, "load", side_effect=FileNotFoundError),
        ):
            rc = mod.main()

        assert rc == 1
        assert "no context available" in capsys.readouterr().out.lower()

    def test_explicit_missing_run_dir_propagates_context_error(self, tmp_path, monkeypatch):
        missing = tmp_path / "missing-run"
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--run-dir", str(missing)])

        with patch.object(mod.conforma_context_ops, "discover_run_dir", side_effect=FileNotFoundError):
            try:
                mod.main()
            except FileNotFoundError:
                pass
            else:
                raise AssertionError("main() should propagate an explicit run-directory error")

    def test_broken_guide_reports_details_to_stderr(self, tmp_path, monkeypatch, capsys):
        guide = tmp_path / "broken-guide.md"
        guide.write_text("[missing](#not-there)\n", encoding="utf-8")
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--guide-file", str(guide)])

        rc = mod.main()
        captured = capsys.readouterr()

        assert rc == 1
        assert "Broken links (1)" in captured.err
        assert "#not-there" in captured.err

    def test_module_entry_point_exits_with_main_result(self, tmp_path, monkeypatch):
        guide = tmp_path / "guide.md"
        guide.write_text("# Guide\n\nNo links here.", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["validate_guide_links.py", "--guide-file", str(guide)])

        with pytest.raises(SystemExit) as error:
            runpy.run_path(str(mod.__file__), run_name="__main__")

        assert error.value.code == 0
