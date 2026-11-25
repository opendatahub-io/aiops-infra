"""Tests for conforma-analyze submit_resolution_guide.py.

The guide is submitted to {environment}/conforma-resolution-guide.md on the
release branch. Legacy guides in prod/future/build_type_latest/ and the repo root are
cleaned up automatically when --metadata-file is provided.
"""

from __future__ import annotations

import json
import runpy
from unittest.mock import MagicMock, patch

import pytest
import yaml

import conforma_context_ops
import submit_resolution_guide as mod

REAL_RESOLVE_WRITE_AUTHORIZATION = conforma_context_ops.resolve_write_authorization


@pytest.fixture(autouse=True)
def authorized_submission_for_github_api_tests(monkeypatch):
    """Keep legacy GitHub API tests focused on requests, not shared auth state."""
    monkeypatch.setattr(mod, "_get_github_token", lambda: "test-token")
    monkeypatch.setattr(
        conforma_context_ops,
        "resolve_write_authorization",
        lambda run_dir, action, fingerprint: {
            "authorized": True,
            "source": "test",
            "preview_fingerprint": fingerprint,
        },
    )


@pytest.fixture
def sample_guide(tmp_path, monkeypatch):
    """Create a guide artifact in an active run context."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    guide = run_dir / "conforma-resolution-guide.md"
    guide.write_text("# Test Guide\n\nSome content.", encoding="utf-8")
    conforma_context_ops.create(
        run_dir,
        {
            "application": {"release": "rhoai-3.5-ea.2"},
            "environment": "prod",
            "steps": {"resolution_guide": {"status": "completed", "guide_file": guide.name}},
        },
    )
    work_dir = tmp_path / ".conforma"
    work_dir.mkdir()
    (work_dir / ".conforma-active").symlink_to(run_dir)
    monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
    return guide


@pytest.fixture
def sample_metadata(tmp_path):
    """Create a sample fetch-metadata.json file."""
    meta = tmp_path / "fetch-metadata.json"
    meta.write_text(
        json.dumps(
            {
                "releases": {
                    "rhoai-3.5-ea.2": {
                        "path": "~/.conforma/20260610/rhoai-3.5-ea.2.csv",
                        "source_path": "prod/future/build_type_latest/conforma-violations-report.csv",
                        "created_at": "2026-06-10T12:00:00Z",
                        "source_sha": "abc123",
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    return meta


class TestDryRun:
    def test_dry_run_does_not_call_api(self, sample_guide):
        with patch.object(mod.requests, "get") as mock_get, patch.object(mod.requests, "put") as mock_put:
            result = mod.submit_resolution_guide(
                guide_file=str(sample_guide),
                release="rhoai-3.5-ea.2",
                environment="prod",
            )
            mock_get.assert_not_called()
            mock_put.assert_not_called()

        assert result["dry_run"] is True
        assert result["committed"] is False
        assert "rhoai-3.5-ea.2" in result["url"]
        assert result["target_path"] == "prod/conforma-resolution-guide.md"

    def test_dry_run_targets_environment_dir(self, sample_guide):
        result = mod.submit_resolution_guide(
            guide_file=str(sample_guide),
            release="rhoai-3.5-ea.2",
            environment="prod",
        )
        assert result["target_path"] == "prod/conforma-resolution-guide.md"
        assert result["branch"] == "rhoai-3.5-ea.2"

    def test_dry_run_stage_environment(self, sample_guide):
        conforma_context_ops.put(sample_guide.parent, "environment", "stage")
        result = mod.submit_resolution_guide(
            guide_file=str(sample_guide),
            release="rhoai-3.5-ea.2",
            environment="stage",
        )
        assert result["target_path"] == "stage/conforma-resolution-guide.md"
        assert "stage" in result["url"]

    def test_dry_run_includes_local_guide_file(self, sample_guide):
        result = mod.submit_resolution_guide(
            guide_file=str(sample_guide),
            release="rhoai-3.5-ea.2",
            environment="prod",
        )
        assert "local_guide_file" in result
        assert result["local_guide_file"] == str(sample_guide)

    def test_dry_run_includes_skip_display_with_link(self, sample_guide):
        result = mod.submit_resolution_guide(
            guide_file=str(sample_guide),
            release="rhoai-3.5-ea.2",
            environment="prod",
        )
        assert "skip_display" in result
        assert sample_guide.name in result["skip_display"]
        assert f"]({sample_guide})" in result["skip_display"]


class TestFileNotFound:
    def test_missing_guide_file(self, tmp_path):
        result = mod.submit_resolution_guide(
            guide_file=str(tmp_path / "nonexistent.md"),
            release="rhoai-3.5-ea.2",
            environment="prod",
        )
        assert "error" in result
        assert result["committed"] is False


class TestBranchCheck:
    def test_branch_not_found(self, sample_guide):
        conforma_context_ops.put(sample_guide.parent, "application.release", "rhoai-99.99")
        branch_resp = MagicMock(status_code=404)
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", return_value=branch_resp),
        ):
            result = mod.submit_resolution_guide(
                guide_file=str(sample_guide),
                release="rhoai-99.99",
                environment="prod",
                submit=True,
            )
        assert "error" in result
        assert "not found" in result["error"].lower()
        assert result["committed"] is False

    def test_branch_check_request_failure_returns_false(self):
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", side_effect=mod.requests.RequestException("offline")),
        ):
            assert mod._check_branch_exists("test/repo", "rhoai-3.5") is False


class TestExistingFileLookup:
    @pytest.mark.parametrize(
        "response",
        [
            mod.requests.RequestException("offline"),
            json.JSONDecodeError("bad", "", 0),
            KeyError("sha"),
        ],
    )
    def test_lookup_failures_return_none(self, response):
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", side_effect=response),
        ):
            assert mod._get_existing_file_sha("test/repo", "guide.md", "main") is None

    def test_branch_check_request_failure_returns_false(self):
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", side_effect=mod.requests.RequestException("offline")),
        ):
            assert mod._check_branch_exists("owner/repo", "rhoai-3.5") is False


class TestGitHubHelperFailures:
    def test_existing_file_sha_returns_none_for_request_failure(self):
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", side_effect=mod.requests.RequestException("offline")),
        ):
            assert mod._get_existing_file_sha("owner/repo", "guide.md", "rhoai-3.5") is None

    @pytest.mark.parametrize("response_error", [json.JSONDecodeError("bad json", "", 0), KeyError("sha")])
    def test_existing_file_sha_returns_none_for_invalid_response(self, response_error):
        response = MagicMock(status_code=200)
        response.json.side_effect = response_error
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", return_value=response),
        ):
            assert mod._get_existing_file_sha("owner/repo", "guide.md", "rhoai-3.5") is None

    def test_headers_include_token_and_github_api_headers(self):
        with patch.object(mod, "_get_github_token", return_value="token"):
            assert mod._gh_headers() == {
                "Authorization": "token token",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }

    def test_delete_file_returns_none_when_file_is_absent(self):
        with patch.object(mod, "_get_existing_file_sha", return_value=None):
            assert mod._delete_file_if_exists("owner/repo", "guide.md", "rhoai-3.5", "remove") is None

    def test_delete_file_returns_deleted_record(self):
        response = MagicMock(status_code=200)
        with (
            patch.object(mod, "_get_existing_file_sha", return_value="sha"),
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "delete", return_value=response),
        ):
            assert mod._delete_file_if_exists("owner/repo", "guide.md", "rhoai-3.5", "remove") == {
                "deleted": "guide.md",
                "branch": "rhoai-3.5",
            }

    @pytest.mark.parametrize(
        "delete_side_effect, status_code",
        [(mod.requests.RequestException("offline"), 200), (None, 500)],
    )
    def test_delete_file_returns_none_when_delete_fails(self, delete_side_effect, status_code):
        response = MagicMock(status_code=status_code)
        with (
            patch.object(mod, "_get_existing_file_sha", return_value="sha"),
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "delete", side_effect=delete_side_effect, return_value=response),
        ):
            assert mod._delete_file_if_exists("owner/repo", "guide.md", "rhoai-3.5", "remove") is None


class TestCreateNewFile:
    def test_creates_file_when_not_exists(self, sample_guide):
        branch_resp = MagicMock(status_code=200)
        contents_resp = MagicMock(status_code=404)
        put_resp = MagicMock(status_code=201)
        put_resp.json.return_value = {
            "content": {
                "html_url": "https://github.com/test/repo/blob/rhoai-3.5-ea.2/prod/conforma-resolution-guide.md",
                "sha": "abc123",
            }
        }

        def mock_get(url, **kwargs):
            if "branches" in url:
                return branch_resp
            return contents_resp

        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", side_effect=mock_get),
            patch.object(mod.requests, "put", return_value=put_resp),
        ):
            result = mod.submit_resolution_guide(
                guide_file=str(sample_guide),
                release="rhoai-3.5-ea.2",
                environment="prod",
                submit=True,
            )

        assert result["committed"] is True
        assert result["overwritten"] is False
        assert result["sha"] == "abc123"


class TestUpdateExistingFile:
    def test_updates_file_with_sha(self, sample_guide):
        existing_sha = "existingsha456"
        branch_resp = MagicMock(status_code=200)
        contents_resp = MagicMock(status_code=200)
        contents_resp.json.return_value = {"sha": existing_sha}
        put_resp = MagicMock(status_code=200)
        put_resp.json.return_value = {
            "content": {
                "html_url": "https://github.com/test/repo/blob/rhoai-3.5-ea.2/guide.md",
                "sha": "newsha789",
            }
        }

        def mock_get(url, **kwargs):
            if "branches" in url:
                return branch_resp
            return contents_resp

        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", side_effect=mock_get),
            patch.object(mod.requests, "put", return_value=put_resp) as mock_put,
        ):
            result = mod.submit_resolution_guide(
                guide_file=str(sample_guide),
                release="rhoai-3.5-ea.2",
                environment="prod",
                submit=True,
            )

        assert result["committed"] is True
        assert result["overwritten"] is True
        payload = mock_put.call_args[1]["json"]
        assert payload["sha"] == existing_sha


class TestResolveOldPath:
    def test_derives_old_path_from_metadata(self, sample_metadata):
        result = mod._resolve_old_path(
            metadata_file=str(sample_metadata),
            release="rhoai-3.5-ea.2",
        )
        assert result == "prod/future/build_type_latest/conforma-violations-resolution-guide.md"

    def test_returns_none_without_metadata(self):
        assert mod._resolve_old_path(None, "rhoai-3.5-ea.2") is None

    def test_returns_none_for_missing_file(self, tmp_path):
        result = mod._resolve_old_path(str(tmp_path / "nonexistent.json"), "rhoai-3.5-ea.2")
        assert result is None

    def test_returns_none_for_missing_release_key(self, sample_metadata):
        result = mod._resolve_old_path(str(sample_metadata), "rhoai-99.99")
        assert result is None

    def test_returns_none_for_malformed_json(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("not json", encoding="utf-8")
        assert mod._resolve_old_path(str(bad), "rhoai-3.5-ea.2") is None

    @pytest.mark.parametrize("payload", ["[]", '{"releases": {"rhoai-3.5-ea.2": null}}'])
    def test_returns_none_for_invalid_metadata_shape(self, tmp_path, payload):
        metadata = tmp_path / "metadata.json"
        metadata.write_text(payload, encoding="utf-8")
        assert mod._resolve_old_path(str(metadata), "rhoai-3.5-ea.2") is None

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"releases": {"rhoai-3.5-ea.2": {}}},
            {"releases": {"rhoai-3.5-ea.2": {"source_path": None}}},
        ],
    )
    def test_returns_none_for_incomplete_metadata(self, tmp_path, payload):
        metadata = tmp_path / "metadata.json"
        metadata.write_text(json.dumps(payload), encoding="utf-8")
        assert mod._resolve_old_path(str(metadata), "rhoai-3.5-ea.2") is None


class TestEnvironmentTargetPath:
    def test_prod_targets_prod_dir(self, sample_guide):
        result = mod.submit_resolution_guide(
            guide_file=str(sample_guide),
            release="rhoai-3.5-ea.2",
            environment="prod",
        )
        assert result["target_path"] == "prod/conforma-resolution-guide.md"

    def test_stage_targets_stage_dir(self, sample_guide):
        conforma_context_ops.put(sample_guide.parent, "environment", "stage")
        result = mod.submit_resolution_guide(
            guide_file=str(sample_guide),
            release="rhoai-3.5-ea.2",
            environment="stage",
        )
        assert result["target_path"] == "stage/conforma-resolution-guide.md"

    def test_no_error_without_metadata(self, sample_guide):
        result = mod.submit_resolution_guide(
            guide_file=str(sample_guide),
            release="rhoai-3.5-ea.2",
            environment="prod",
        )
        assert "error" not in result


class TestErrorHandling:
    def test_api_error_returns_error_dict(self, sample_guide):
        branch_resp = MagicMock(status_code=200)
        contents_resp = MagicMock(status_code=404)
        put_resp = MagicMock(status_code=422)
        put_resp.json.return_value = {"message": "Validation Failed"}
        put_resp.text = "Validation Failed"

        def mock_get(url, **kwargs):
            if "branches" in url:
                return branch_resp
            return contents_resp

        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", side_effect=mock_get),
            patch.object(mod.requests, "put", return_value=put_resp),
        ):
            result = mod.submit_resolution_guide(
                guide_file=str(sample_guide),
                release="rhoai-3.5-ea.2",
                environment="prod",
                submit=True,
            )

        assert "error" in result
        assert result["committed"] is False

    def test_put_request_failure_returns_error(self, sample_guide):
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod, "_check_branch_exists", return_value=True),
            patch.object(mod, "_get_existing_file_sha", return_value=None),
            patch.object(mod.requests, "put", side_effect=mod.requests.RequestException("offline")),
        ):
            result = mod.submit_resolution_guide(
                str(sample_guide),
                "rhoai-3.5-ea.2",
                "prod",
                submit=True,
            )
        assert result == {"error": "GitHub API request failed: offline", "committed": False}

    def test_protected_branch_error_is_actionable(self, sample_guide):
        response = MagicMock(status_code=422, text="protected branch")
        response.json.return_value = {"message": "Protected branch update rejected"}
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod, "_check_branch_exists", return_value=True),
            patch.object(mod, "_get_existing_file_sha", return_value=None),
            patch.object(mod.requests, "put", return_value=response),
        ):
            result = mod.submit_resolution_guide(str(sample_guide), "rhoai-3.5-ea.2", "prod", submit=True)
        assert "protected" in result["error"].lower()
        assert "PR mode" in result["error"]

    @pytest.mark.parametrize("text", ["", "not-json"])
    def test_api_error_with_invalid_json_uses_response_text(self, sample_guide, text):
        response = MagicMock(status_code=500, text=text)
        response.json.side_effect = json.JSONDecodeError("bad", "", 0)
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod, "_check_branch_exists", return_value=True),
            patch.object(mod, "_get_existing_file_sha", return_value=None),
            patch.object(mod.requests, "put", return_value=response),
        ):
            result = mod.submit_resolution_guide(str(sample_guide), "rhoai-3.5-ea.2", "prod", submit=True)
        expected = text or "Unknown error"
        assert result["error"] == f"GitHub API error 500: {expected}"

    def test_success_with_invalid_json_uses_fallback_url(self, sample_guide):
        response = MagicMock(status_code=201)
        response.json.side_effect = json.JSONDecodeError("bad", "", 0)
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod, "_check_branch_exists", return_value=True),
            patch.object(mod, "_get_existing_file_sha", return_value=None),
            patch.object(mod.requests, "put", return_value=response),
        ):
            result = mod.submit_resolution_guide(str(sample_guide), "rhoai-3.5-ea.2", "prod", submit=True)
        assert result["committed"] is True
        assert result["url"].endswith("/rhoai-3.5-ea.2/prod/conforma-resolution-guide.md")
        assert result["sha"] == ""


class TestCleanup:
    def test_successful_submit_records_deleted_legacy_paths(self, sample_guide, sample_metadata):
        response = MagicMock(status_code=201)
        response.json.return_value = {"content": {"html_url": "https://guide", "sha": "new"}}
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod, "_check_branch_exists", return_value=True),
            patch.object(mod, "_get_existing_file_sha", side_effect=[None, "old-sha", "root-sha"]),
            patch.object(mod.requests, "put", return_value=response),
            patch.object(mod.requests, "delete", return_value=MagicMock(status_code=200)) as delete,
        ):
            result = mod.submit_resolution_guide(
                str(sample_guide),
                "rhoai-3.5-ea.2",
                "prod",
                metadata_file=str(sample_metadata),
                submit=True,
            )
        assert result["cleaned_up"] == [
            "prod/future/build_type_latest/conforma-violations-resolution-guide.md",
            "conforma-resolution-guide.md",
        ]
        assert delete.call_count == 2

    def test_empty_environment_still_checks_root_cleanup(self, sample_guide, monkeypatch):
        class EqualFilename:
            def __str__(self):
                return "conforma-resolution-guide.md"

            def __ne__(self, other):
                return False

        monkeypatch.setattr(mod, "DEFAULT_FILENAME", EqualFilename())
        response = MagicMock(status_code=201)
        response.json.return_value = {"content": {"html_url": "https://guide", "sha": "new"}}
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod, "_check_branch_exists", return_value=True),
            patch.object(mod, "_get_existing_file_sha", return_value=None),
            patch.object(mod.requests, "put", return_value=response),
            patch.object(mod.requests, "delete") as delete,
        ):
            result = mod.submit_resolution_guide(str(sample_guide), "rhoai-3.5-ea.2", "prod", submit=True)
        assert result["target_path"] == "prod/conforma-resolution-guide.md"
        delete.assert_not_called()


class TestDeleteFile:
    def test_deletes_existing_file(self):
        with (
            patch.object(mod, "_get_existing_file_sha", return_value="sha"),
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "delete", return_value=MagicMock(status_code=200)),
        ):
            result = mod._delete_file_if_exists("test/repo", "old.md", "main", "remove")
        assert result == {"deleted": "old.md", "branch": "main"}

    def test_delete_request_failure_returns_none(self):
        with (
            patch.object(mod, "_get_existing_file_sha", return_value="sha"),
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "delete", side_effect=mod.requests.RequestException("offline")),
        ):
            assert mod._delete_file_if_exists("test/repo", "old.md", "main", "remove") is None

    def _submit_with_response(self, sample_guide, response):
        branch_resp = MagicMock(status_code=200)
        contents_resp = MagicMock(status_code=404)

        def mock_get(url, **kwargs):
            return branch_resp if "branches" in url else contents_resp

        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", side_effect=mock_get),
            patch.object(mod.requests, "put", return_value=response),
        ):
            return mod.submit_resolution_guide(
                guide_file=str(sample_guide),
                release="rhoai-3.5-ea.2",
                environment="prod",
                submit=True,
            )

    def test_request_failure_returns_error(self, sample_guide):
        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", return_value=MagicMock(status_code=200)),
            patch.object(mod.requests, "put", side_effect=mod.requests.RequestException("offline")),
        ):
            result = mod.submit_resolution_guide(str(sample_guide), "rhoai-3.5-ea.2", "prod", submit=True)
        assert result == {"error": "GitHub API request failed: offline", "committed": False}

    def test_protected_branch_error_is_actionable(self, sample_guide):
        response = MagicMock(status_code=422, text="protected branch")
        response.json.return_value = {"message": "Protected branch policy"}
        result = self._submit_with_response(sample_guide, response)
        assert result["committed"] is False
        assert "protected" in result["error"].lower()
        assert "PR mode" in result["error"]

    @pytest.mark.parametrize(
        "json_side_effect, text", [(ValueError("bad json"), "plain error"), (ValueError("bad json"), "")]
    )
    def test_api_error_handles_non_json_response(self, sample_guide, json_side_effect, text):
        response = MagicMock(status_code=500, text=text)
        response.json.side_effect = json_side_effect
        result = self._submit_with_response(sample_guide, response)
        assert result["committed"] is False
        assert "GitHub API error 500" in result["error"]

    def test_success_with_malformed_json_uses_fallback_url(self, sample_guide):
        response = MagicMock(status_code=201)
        response.json.side_effect = json.JSONDecodeError("bad json", "", 0)
        result = self._submit_with_response(sample_guide, response)
        assert result["committed"] is True
        assert result["sha"] == ""
        assert result["url"].endswith("/rhoai-3.5-ea.2/prod/conforma-resolution-guide.md")

    def test_success_cleans_up_legacy_paths(self, sample_guide, sample_metadata):
        response = MagicMock(status_code=201)
        response.json.return_value = {"content": {"html_url": "https://example/guide", "sha": "new"}}
        with (
            patch.object(mod, "_check_branch_exists", return_value=True),
            patch.object(mod, "_get_existing_file_sha", return_value=None),
            patch.object(mod.requests, "put", return_value=response),
            patch.object(
                mod, "_delete_file_if_exists", side_effect=[{"deleted": "old.md"}, {"deleted": "root.md"}]
            ) as delete,
            patch.object(mod, "_get_github_token", return_value="token"),
        ):
            result = mod.submit_resolution_guide(
                str(sample_guide), "rhoai-3.5-ea.2", "prod", metadata_file=str(sample_metadata), submit=True
            )
        assert result["cleaned_up"] == ["old.md", "root.md"]
        assert delete.call_count == 2

    def test_success_omits_cleanup_when_legacy_files_are_absent(self, sample_guide, sample_metadata):
        response = MagicMock(status_code=201)
        response.json.return_value = {"content": {"html_url": "https://example/guide", "sha": "new"}}
        with (
            patch.object(mod, "_check_branch_exists", return_value=True),
            patch.object(mod, "_get_existing_file_sha", return_value=None),
            patch.object(mod.requests, "put", return_value=response),
            patch.object(mod, "_delete_file_if_exists", return_value=None) as delete,
            patch.object(mod, "_get_github_token", return_value="token"),
        ):
            result = mod.submit_resolution_guide(
                str(sample_guide),
                "rhoai-3.5-ea.2",
                "prod",
                metadata_file=str(sample_metadata),
                submit=True,
            )
        assert "cleaned_up" not in result
        assert delete.call_count == 2


class TestContextIntegration:
    """Tests for context-based parameter discovery in main()."""

    def _setup_run_with_guide(self, tmp_path):
        """Create a run directory with context.yaml and a guide file."""
        run_dir = tmp_path / "20260703-120000"
        run_dir.mkdir()

        guide = run_dir / "conforma-resolution-guide.md"
        guide.write_text("# Guide\n\nContent.", encoding="utf-8")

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

    def test_reads_params_from_context(self, tmp_path, monkeypatch):
        """Zero-arg invocation resolves guide, release, environment from context."""
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py"])

        rc = mod.main()
        assert rc == 0

    def test_updates_context_after_submit(self, tmp_path, monkeypatch):
        """Explicit submission records its result in the active run context."""
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py", "--submit"])

        branch_resp = MagicMock(status_code=200)
        contents_resp = MagicMock(status_code=404)
        put_resp = MagicMock(status_code=201)
        put_resp.json.return_value = {"content": {"html_url": "https://github.com/test/blob/guide.md", "sha": "abc"}}

        def mock_get(url, **kwargs):
            if "branches" in url:
                return branch_resp
            return contents_resp

        with (
            patch.object(mod, "_get_github_token", return_value="token"),
            patch.object(mod.requests, "get", side_effect=mock_get),
            patch.object(mod.requests, "put", return_value=put_resp),
            patch.object(mod.requests, "delete", return_value=MagicMock(status_code=404)),
        ):
            rc = mod.main()

        assert rc == 0
        ctx = conforma_context_ops.load(run_dir)
        assert ctx["steps"]["submit"]["status"] == "completed"

    def test_submit_error_is_persisted_as_failed(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py", "--submit"])
        with patch.object(mod, "submit_resolution_guide", return_value={"error": "denied", "committed": False}):
            assert mod.main() == 1

        assert conforma_context_ops.get(run_dir, "steps.submit.status") == "failed"

    def test_cli_overrides_context(self, tmp_path, monkeypatch):
        """Explicit CLI args override context values."""
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        guide = run_dir / "conforma-resolution-guide.md"
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr(
            "sys.argv",
            [
                "submit_resolution_guide.py",
                "--guide-file",
                str(guide),
                "--release",
                "rhoai-3.4",
                "--environment",
                "stage",
            ],
        )

        rc = mod.main()
        assert rc == 0

    def test_no_context_requires_explicit_args(self, tmp_path, monkeypatch):
        """Without context and without required args, main() exits with error."""
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "empty"))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py"])

        with pytest.raises(SystemExit):
            mod.main()

    def test_explicit_run_dir_missing_context_is_not_silently_ignored(self, tmp_path, monkeypatch):
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py", "--run-dir", str(tmp_path / "missing")])
        with pytest.raises(FileNotFoundError):
            mod.main()

    def test_context_guide_fallback_is_used(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        (run_dir / "conforma-resolution-guide.md").unlink()
        fallback = run_dir / "alternate.md"
        fallback.write_text("# Alternate", encoding="utf-8")
        context = conforma_context_ops.load(run_dir)
        context["steps"]["resolution_guide"]["guide_file"] = "alternate.md"
        (run_dir / "context.yaml").write_text(yaml.dump(context), encoding="utf-8")
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py"])
        assert mod.main() == 0

    def test_context_without_guide_file_returns_one(self, tmp_path, monkeypatch, capsys):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        (run_dir / "conforma-resolution-guide.md").unlink()
        context = conforma_context_ops.load(run_dir)
        context["steps"]["resolution_guide"].pop("guide_file")
        (run_dir / "context.yaml").write_text(yaml.dump(context), encoding="utf-8")
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py"])
        assert mod.main() == 1
        assert "--guide-file is required" in capsys.readouterr().err

    def test_missing_guide_file_returns_one(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "discover_run_dir",
            lambda value: (_ for _ in ()).throw(FileNotFoundError("no active run")),
        )
        monkeypatch.setattr(mod.conforma_context_ops, "load", lambda value: (_ for _ in ()).throw(FileNotFoundError))
        monkeypatch.setattr(mod.conforma_context_ops, "resolve_arg", lambda *args: "value")
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py"])
        assert mod.main() == 1
        assert "--guide-file is required" in capsys.readouterr().err

    def test_main_reports_submit_error(self, sample_guide, monkeypatch, capsys):
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "discover_run_dir",
            lambda value: (_ for _ in ()).throw(FileNotFoundError("no active run")),
        )
        monkeypatch.setattr(mod.conforma_context_ops, "load", lambda value: (_ for _ in ()).throw(FileNotFoundError))
        monkeypatch.setattr(
            "sys.argv",
            [
                "submit_resolution_guide.py",
                "--guide-file",
                str(sample_guide),
                "--release",
                "rhoai-3.5",
                "--environment",
                "prod",
            ],
        )
        with patch.object(mod, "submit_resolution_guide", return_value={"error": "failed", "committed": False}):
            assert mod.main() == 1
        assert "ERROR: failed" in capsys.readouterr().err

    def test_main_discovers_metadata_file(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        (run_dir / "fetch-metadata.json").write_text("{}", encoding="utf-8")
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py"])
        with patch.object(mod, "submit_resolution_guide", wraps=mod.submit_resolution_guide) as submit:
            assert mod.main() == 0
        assert submit.call_args.kwargs["metadata_file"] == str(run_dir / "fetch-metadata.json")

    def test_context_without_canonical_or_fallback_guide_returns_one(self, tmp_path, monkeypatch, capsys):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        monkeypatch.setattr(mod.conforma_context_ops, "discover_run_dir", lambda value: run_dir)
        monkeypatch.setattr(mod.conforma_context_ops, "load", lambda value: {})
        monkeypatch.setattr(mod.conforma_context_ops, "resolve_arg", lambda *args: "value")
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py"])
        assert mod.main() == 1
        assert "--guide-file is required" in capsys.readouterr().err

    def test_context_fallback_without_guide_file_returns_one(self, tmp_path, monkeypatch, capsys):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        (run_dir / "conforma-resolution-guide.md").unlink()
        context = conforma_context_ops.load(run_dir)
        context["steps"]["resolution_guide"].pop("guide_file")
        (run_dir / "context.yaml").write_text(yaml.dump(context), encoding="utf-8")
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py"])
        assert mod.main() == 1
        assert "--guide-file is required" in capsys.readouterr().err

    def test_module_entry_point_exits_successfully(self, sample_guide, monkeypatch):
        monkeypatch.setattr(
            "sys.argv",
            [
                "submit_resolution_guide.py",
                "--guide-file",
                str(sample_guide),
                "--release",
                "rhoai-3.5",
                "--environment",
                "prod",
            ],
        )
        with pytest.raises(SystemExit) as raised:
            runpy.run_path(mod.__file__, run_name="__main__")
        assert raised.value.code == 0


class TestLoadCreatedJiraKeys:
    """_load_created_jira_keys defensively extracts created keys from jira_sync.json."""

    def _write_sync(self, tmp_path, payload):
        (tmp_path / "jira_sync.json").write_text(payload, encoding="utf-8")
        return tmp_path

    def test_none_run_dir(self):
        assert mod._load_created_jira_keys(None) == []

    def test_missing_file(self, tmp_path):
        assert mod._load_created_jira_keys(tmp_path) == []

    def test_malformed_json(self, tmp_path):
        self._write_sync(tmp_path, "{not valid json")
        assert mod._load_created_jira_keys(tmp_path) == []

    def test_non_dict_payload(self, tmp_path):
        self._write_sync(tmp_path, "[1, 2, 3]")
        assert mod._load_created_jira_keys(tmp_path) == []

    def test_no_violations(self, tmp_path):
        self._write_sync(tmp_path, json.dumps({"violations": []}))
        assert mod._load_created_jira_keys(tmp_path) == []

    def test_extracts_unique_created_keys(self, tmp_path):
        self._write_sync(
            tmp_path,
            json.dumps(
                {
                    "violations": [
                        {
                            "groups": [
                                {"created": {"key": "RHOAIENG-1", "url": "u1"}},
                                {"created": {"key": "RHOAIENG-2", "url": "u2"}},
                                {"created": {"key": "RHOAIENG-1", "url": "u1"}},  # duplicate
                                {"created": None},
                            ]
                        },
                        {
                            "groups": [
                                {"existing": {"key": "RHOAIENG-9", "url": "u9"}},  # not created -> ignored
                                {"created": "not-a-dict"},  # defensive: ignored
                            ]
                        },
                    ]
                }
            ),
        )
        assert mod._load_created_jira_keys(tmp_path) == ["RHOAIENG-1", "RHOAIENG-2"]


class TestPostGuideUrlComments:
    """_post_guide_url_comments is non-blocking and only comments created keys."""

    def _write_created(self, tmp_path):
        (tmp_path / "jira_sync.json").write_text(
            json.dumps({"violations": [{"groups": [{"created": {"key": "RHOAIENG-1", "url": "u1"}}]}]}),
            encoding="utf-8",
        )

    def test_no_keys_is_noop(self, tmp_path):
        assert mod._post_guide_url_comments(tmp_path, "https://guide") == []

    def test_posts_for_created_keys(self, tmp_path):
        self._write_created(tmp_path)
        fake = MagicMock()
        fake.add_guide_url_comment.return_value = ["guide-commented RHOAIENG-1"]
        with patch.dict("sys.modules", {"conforma_jira_ticket_ops": fake}):
            actions = mod._post_guide_url_comments(tmp_path, "https://guide")
        fake.add_guide_url_comment.assert_called_once_with(["RHOAIENG-1"], "https://guide")
        assert actions == ["guide-commented RHOAIENG-1"]

    def test_import_failure_is_non_blocking(self, tmp_path):
        self._write_created(tmp_path)
        import builtins

        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "conforma_jira_ticket_ops":
                raise ImportError("blocked")
            return real_import(name, *args, **kwargs)

        with patch.object(builtins, "__import__", side_effect=fake_import):
            assert mod._post_guide_url_comments(tmp_path, "https://guide") == []

    def test_comment_exception_is_non_blocking(self, tmp_path):
        self._write_created(tmp_path)
        fake = MagicMock()
        fake.add_guide_url_comment.side_effect = RuntimeError("jira down")
        with patch.dict("sys.modules", {"conforma_jira_ticket_ops": fake}):
            assert mod._post_guide_url_comments(tmp_path, "https://guide") == []


class TestSubmitGuideUrlCommentIntegration:
    """main() posts the guide URL only after a successful (committed) submit."""

    def _setup_run_with_guide(self, tmp_path):
        run_dir = tmp_path / "20260703-120000"
        run_dir.mkdir()
        (run_dir / "conforma-resolution-guide.md").write_text("# Guide\n\nContent.", encoding="utf-8")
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
        (run_dir / "context.yaml").write_text(yaml.dump(context), encoding="utf-8")
        work_dir = tmp_path / ".conforma"
        work_dir.mkdir(exist_ok=True)
        (work_dir / ".conforma-active").symlink_to(run_dir)
        return run_dir, work_dir

    def _committed_submit_context(self):
        branch_resp = MagicMock(status_code=200)
        contents_resp = MagicMock(status_code=404)
        put_resp = MagicMock(status_code=201)
        put_resp.json.return_value = {"content": {"html_url": "https://github.com/test/blob/guide.md", "sha": "abc"}}

        def mock_get(url, **kwargs):
            if "branches" in url:
                return branch_resp
            return contents_resp

        from contextlib import ExitStack

        stack = ExitStack()
        stack.enter_context(patch.object(mod, "_get_github_token", return_value="token"))
        stack.enter_context(patch.object(mod.requests, "get", side_effect=mock_get))
        stack.enter_context(patch.object(mod.requests, "put", return_value=put_resp))
        stack.enter_context(patch.object(mod.requests, "delete", return_value=MagicMock(status_code=404)))
        return stack

    def test_posts_comment_on_successful_submit(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        (run_dir / "jira_sync.json").write_text(
            json.dumps({"violations": [{"groups": [{"created": {"key": "RHOAIENG-1", "url": "u1"}}]}]}),
            encoding="utf-8",
        )
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py", "--submit"])

        fake = MagicMock()
        fake.add_guide_url_comment.return_value = ["guide-commented RHOAIENG-1"]
        with self._committed_submit_context(), patch.dict("sys.modules", {"conforma_jira_ticket_ops": fake}):
            rc = mod.main()

        assert rc == 0
        fake.add_guide_url_comment.assert_called_once_with(["RHOAIENG-1"], "https://github.com/test/blob/guide.md")

    def test_no_comment_when_no_created_keys(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        (run_dir / "jira_sync.json").write_text(
            json.dumps({"violations": [{"groups": [{"existing": {"key": "RHOAIENG-9", "url": "u9"}}]}]}),
            encoding="utf-8",
        )
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py", "--submit"])

        fake = MagicMock()
        with self._committed_submit_context(), patch.dict("sys.modules", {"conforma_jira_ticket_ops": fake}):
            rc = mod.main()

        assert rc == 0
        fake.add_guide_url_comment.assert_not_called()

    def test_dry_run_does_not_post_comment(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        (run_dir / "jira_sync.json").write_text(
            json.dumps({"violations": [{"groups": [{"created": {"key": "RHOAIENG-1", "url": "u1"}}]}]}),
            encoding="utf-8",
        )
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py"])

        fake = MagicMock()
        with patch.dict("sys.modules", {"conforma_jira_ticket_ops": fake}):
            rc = mod.main()

        assert rc == 0
        fake.add_guide_url_comment.assert_not_called()

    def test_comment_failure_does_not_fail_submit(self, tmp_path, monkeypatch):
        run_dir, work_dir = self._setup_run_with_guide(tmp_path)
        (run_dir / "jira_sync.json").write_text(
            json.dumps({"violations": [{"groups": [{"created": {"key": "RHOAIENG-1", "url": "u1"}}]}]}),
            encoding="utf-8",
        )
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr("sys.argv", ["submit_resolution_guide.py", "--submit"])

        fake = MagicMock()
        fake.add_guide_url_comment.side_effect = RuntimeError("jira down")
        with self._committed_submit_context(), patch.dict("sys.modules", {"conforma_jira_ticket_ops": fake}):
            rc = mod.main()

        # The submit succeeds even though commenting failed.
        assert rc == 0
        ctx = conforma_context_ops.load(run_dir)
        assert ctx["steps"]["submit"]["status"] == "completed"


class TestUnattendedSubmission:
    def _create_run(self, tmp_path, execution_mode="interactive"):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        guide = run_dir / "conforma-resolution-guide.md"
        guide.write_text("# Guide\n\nValidated content.\n", encoding="utf-8")
        context = {
            "execution_mode": execution_mode,
            "application": {"release": "rhoai-3.5"},
            "environment": "prod",
            "steps": {
                "resolution_guide": {
                    "status": "completed",
                    "guide_file": guide.name,
                },
            },
        }
        conforma_context_ops.create(run_dir, context)
        return run_dir, guide

    def _activate_real_authorization(self, run_dir, monkeypatch):
        work_dir = run_dir.parent / ".conforma"
        work_dir.mkdir(exist_ok=True)
        (work_dir / ".conforma-active").symlink_to(run_dir)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr(
            conforma_context_ops,
            "resolve_write_authorization",
            REAL_RESOLVE_WRITE_AUTHORIZATION,
        )

    def _successful_github_response(self):
        branch = MagicMock(status_code=200)
        absent_file = MagicMock(status_code=404)
        published = MagicMock(status_code=201)
        published.json.return_value = {"content": {"html_url": "https://guide", "sha": "published-sha"}}

        def get_response(url, **kwargs):
            return branch if "/branches/" in url else absent_file

        return get_response, published

    def test_default_submission_is_read_only_preview(self, tmp_path):
        run_dir, guide = self._create_run(tmp_path)
        with (
            patch.object(mod.requests, "get") as mock_get,
            patch.object(mod.requests, "put") as mock_put,
            patch.object(mod.requests, "delete") as mock_delete,
        ):
            result = mod.submit_resolution_guide(
                str(guide),
                "rhoai-3.5",
                "prod",
                run_dir=run_dir,
            )

        mock_get.assert_not_called()
        mock_put.assert_not_called()
        mock_delete.assert_not_called()
        assert result["dry_run"] is True
        assert result["preview_fingerprint"]
        assert (
            conforma_context_ops.get(run_dir, "steps.resolution_guide.preview_fingerprint")
            == result["preview_fingerprint"]
        )

    def test_unattended_preview_omits_confirmation_question(self, tmp_path):
        run_dir, guide = self._create_run(tmp_path, execution_mode="unattended_all_writes")

        result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", run_dir=run_dir)

        assert result["unattended_action"] == "continue"
        assert "question_text" not in result
        assert "question_options" not in result

    def test_submit_without_authorization_makes_no_github_writes(self, tmp_path, monkeypatch):
        run_dir, guide = self._create_run(tmp_path)
        preview = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", run_dir=run_dir)
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "resolve_write_authorization",
            lambda *args, **kwargs: {"authorized": False, "reason": "interactive_confirmation_required"},
        )
        with (
            patch.object(mod.requests, "get") as mock_get,
            patch.object(mod.requests, "put") as mock_put,
            patch.object(mod.requests, "delete") as mock_delete,
        ):
            result = mod.submit_resolution_guide(
                str(guide),
                "rhoai-3.5",
                "prod",
                submit=True,
                run_dir=run_dir,
            )

        mock_get.assert_not_called()
        mock_put.assert_not_called()
        mock_delete.assert_not_called()
        assert result["committed"] is False
        assert "authorization" in result["error"]
        assert preview["preview_fingerprint"] == conforma_context_ops.get(
            run_dir, "steps.resolution_guide.preview_fingerprint"
        )

    def test_submit_rejects_release_that_differs_from_active_run(self, tmp_path):
        run_dir, guide = self._create_run(tmp_path)
        with (
            patch.object(mod.requests, "get") as mock_get,
            patch.object(mod, "_get_github_token", return_value="test-token"),
        ):
            result = mod.submit_resolution_guide(
                str(guide),
                "rhoai-3.4",
                "prod",
                submit=True,
                run_dir=run_dir,
            )

        mock_get.assert_not_called()
        assert result["committed"] is False
        assert "does not match the active run" in result["error"]

    def test_submit_rejects_missing_metadata_file(self, tmp_path):
        run_dir, guide = self._create_run(tmp_path)
        missing_metadata = tmp_path / "missing-fetch-metadata.json"
        with (
            patch.object(mod.requests, "get") as mock_get,
            patch.object(mod, "_get_github_token", return_value="test-token"),
        ):
            result = mod.submit_resolution_guide(
                str(guide),
                "rhoai-3.5",
                "prod",
                submit=True,
                metadata_file=str(missing_metadata),
                run_dir=run_dir,
            )

        mock_get.assert_not_called()
        assert result["committed"] is False
        assert "metadata" in result["error"].lower()

    @pytest.mark.parametrize(
        "metadata_payload",
        [
            {},
            {"releases": {"rhoai-3.5": {}}},
            {"releases": {"rhoai-3.5": {"source_path": ""}}},
        ],
    )
    def test_submit_rejects_incomplete_metadata(self, tmp_path, metadata_payload):
        run_dir, guide = self._create_run(tmp_path)
        metadata_file = tmp_path / "fetch-metadata.json"
        metadata_file.write_text(json.dumps(metadata_payload), encoding="utf-8")
        with (
            patch.object(mod.requests, "get") as mock_get,
            patch.object(mod, "_get_github_token", return_value="test-token"),
        ):
            result = mod.submit_resolution_guide(
                str(guide),
                "rhoai-3.5",
                "prod",
                submit=True,
                metadata_file=str(metadata_file),
                run_dir=run_dir,
            )

        mock_get.assert_not_called()
        assert result["committed"] is False
        assert "metadata" in result["error"].lower()

    @pytest.mark.parametrize(
        "context",
        [
            [],
            {"steps": "malformed"},
            {"steps": {"resolution_guide": {"status": "pending"}}},
            {"steps": {"resolution_guide": {"status": "completed"}}},
            {
                "steps": {
                    "resolution_guide": {
                        "status": "completed",
                        "guide_file": "/different/run/guide.md",
                    },
                },
            },
        ],
    )
    def test_preview_rejects_invalid_or_unrelated_generated_guide(self, tmp_path, monkeypatch, context):
        run_dir, guide = self._create_run(tmp_path)
        monkeypatch.setattr(mod.conforma_context_ops, "load", lambda path: context)

        result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", run_dir=run_dir)

        assert result["committed"] is False
        assert "error" in result

    def test_submit_rejects_unsupported_execution_mode(self, tmp_path):
        run_dir, guide = self._create_run(tmp_path, execution_mode="unknown")

        result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", submit=True, run_dir=run_dir)

        assert result["committed"] is False
        assert "unsupported execution mode" in result["error"]

    def test_submit_without_active_run_makes_no_github_request(self, tmp_path, monkeypatch):
        guide = tmp_path / "guide.md"
        guide.write_text("# Guide\n", encoding="utf-8")
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "discover_run_dir",
            lambda value=None: (_ for _ in ()).throw(FileNotFoundError("missing active run")),
        )
        with patch.object(mod.requests, "get") as get:
            result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", submit=True)

        get.assert_not_called()
        assert result["committed"] is False
        assert "No active Conforma run" in result["error"]

    def test_preview_without_active_run_remains_read_only(self, tmp_path, monkeypatch):
        guide = tmp_path / "guide.md"
        guide.write_text("# Guide\n", encoding="utf-8")
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "discover_run_dir",
            lambda value=None: (_ for _ in ()).throw(FileNotFoundError("missing active run")),
        )

        result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod")

        assert result["dry_run"] is True
        assert result["committed"] is False

    def test_submit_without_discovered_run_fails_closed(self, tmp_path, monkeypatch):
        guide = tmp_path / "guide.md"
        guide.write_text("# Guide\n", encoding="utf-8")
        monkeypatch.setattr(mod.conforma_context_ops, "discover_run_dir", lambda value=None: None)
        monkeypatch.setattr(mod, "_validate_generated_guide", lambda run_dir, guide_path: {})

        result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", submit=True)

        assert result["committed"] is False
        assert "requires an active Conforma run" in result["error"]

    def test_submit_rejects_environment_that_differs_from_active_run(self, tmp_path):
        run_dir, guide = self._create_run(tmp_path)
        with patch.object(mod.requests, "get") as get:
            result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "stage", submit=True, run_dir=run_dir)

        get.assert_not_called()
        assert result["committed"] is False
        assert "environment does not match" in result["error"]

    def test_unattended_authorization_publishes_current_preview(self, tmp_path, monkeypatch):
        run_dir, guide = self._create_run(tmp_path, execution_mode="unattended_all_writes")
        self._activate_real_authorization(run_dir, monkeypatch)
        preview = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", run_dir=run_dir)
        get_response, published = self._successful_github_response()
        with (
            patch.object(mod.requests, "get", side_effect=get_response),
            patch.object(mod.requests, "put", return_value=published) as put,
            patch.object(mod.requests, "delete", return_value=MagicMock(status_code=404)),
        ):
            result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", submit=True, run_dir=run_dir)

        assert result["committed"] is True
        assert result["preview_fingerprint"] == preview["preview_fingerprint"]
        assert result["write_authorization"]["source"] == "unattended_policy"
        put.assert_called_once()

    def test_interactive_authorization_publishes_confirmed_preview(self, tmp_path, monkeypatch):
        run_dir, guide = self._create_run(tmp_path)
        self._activate_real_authorization(run_dir, monkeypatch)
        preview = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", run_dir=run_dir)
        conforma_context_ops.put(run_dir, "steps.resolution_guide.decision", "confirmed")
        conforma_context_ops.put(
            run_dir,
            "steps.resolution_guide.decision_preview_fingerprint",
            preview["preview_fingerprint"],
        )
        get_response, published = self._successful_github_response()
        with (
            patch.object(mod.requests, "get", side_effect=get_response),
            patch.object(mod.requests, "put", return_value=published) as put,
            patch.object(mod.requests, "delete", return_value=MagicMock(status_code=404)),
        ):
            result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", submit=True, run_dir=run_dir)

        assert result["committed"] is True
        assert result["write_authorization"]["source"] == "interactive_confirmation"
        put.assert_called_once()

    def test_changed_guide_blocks_unattended_write(self, tmp_path, monkeypatch):
        run_dir, guide = self._create_run(tmp_path, execution_mode="unattended_all_writes")
        self._activate_real_authorization(run_dir, monkeypatch)
        mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", run_dir=run_dir)
        guide.write_text("# Changed after preview\n", encoding="utf-8")
        with (
            patch.object(mod.requests, "get") as get,
            patch.object(mod.requests, "put") as put,
            patch.object(mod.requests, "delete") as delete,
        ):
            result = mod.submit_resolution_guide(str(guide), "rhoai-3.5", "prod", submit=True, run_dir=run_dir)

        get.assert_not_called()
        put.assert_not_called()
        delete.assert_not_called()
        assert result["committed"] is False
        assert "stale_preview" in result["error"]
