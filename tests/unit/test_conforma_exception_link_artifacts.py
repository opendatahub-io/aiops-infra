"""Tests for conforma-exception link_artifacts.py."""

from __future__ import annotations

import argparse
import io
import json
import urllib.error
from unittest.mock import patch

import pytest

import link_artifacts as la


class Response:
    def __init__(self, payload=b"{}", status=200):
        self.payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.payload


def http_error(code=500, body=b"error"):
    return urllib.error.HTTPError("url", code, "error", {}, io.BytesIO(body))


class TestBuildProvenanceFooter:
    def test_includes_repo_and_user(self):
        with (
            patch("link_artifacts.getpass.getuser", return_value="testuser"),
            patch("link_artifacts.platform.node", return_value="testhost"),
        ):
            footer = la.build_provenance_footer()
        assert "---" in footer
        assert la.PROVENANCE_REPO in footer
        assert "conforma-exception" in footer
        assert "testuser@testhost" in footer


class TestAddRemoteLinkDryRun:
    def test_dry_run_returns_status_without_api_call(self):
        result = la.add_remote_link(
            "RHOAIENG-123",
            "https://gitlab.example.com/mr/1",
            "Test MR",
            dry_run=True,
        )
        assert result == {
            "status": "dry_run",
            "ticket_key": "RHOAIENG-123",
            "remote_link": "https://gitlab.example.com/mr/1",
        }


class TestRestHelpers:
    def test_auth_and_environment_helpers(self, monkeypatch):
        la._ensure_jira_env()
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        assert la._jira_auth() is None
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        assert la._jira_auth() == ("user@example.com", "dXNlckBleGFtcGxlLmNvbTp0b2tlbg==")

    def test_rest_get_auth_failure_success_and_exception(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        assert la._jira_rest_get("issue/A-1") is None
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        with patch("link_artifacts.urllib.request.urlopen", return_value=Response(b'{"ok": true}')) as opened:
            assert la._jira_rest_get("issue/A-1", fields="labels") == {"ok": True}
            assert "?fields=labels" in opened.call_args.args[0].full_url
        with patch("link_artifacts.urllib.request.urlopen", side_effect=RuntimeError("down")):
            assert la._jira_rest_get("issue/A-1?x=1") is None

    def test_rest_put_all_outcomes(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        assert la._jira_rest_put("issue/A-1", {})["error"] == "JIRA auth not configured"
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        for status in (200, 204):
            with patch("link_artifacts.urllib.request.urlopen", return_value=Response(status=status)):
                assert la._jira_rest_put("issue/A-1", {"x": 1})["ok"] is True
        with patch("link_artifacts.urllib.request.urlopen", side_effect=http_error(400, b"bad request")):
            assert la._jira_rest_put("issue/A-1", {}) == {"ok": False, "status": 400, "error": "bad request"}
        bad_error = http_error(400)
        bad_error.read = lambda: (_ for _ in ()).throw(RuntimeError("cannot read"))
        with patch("link_artifacts.urllib.request.urlopen", side_effect=bad_error):
            assert la._jira_rest_put("issue/A-1", {}) == {"ok": False, "status": 400, "error": ""}
        with patch("link_artifacts.urllib.request.urlopen", side_effect=RuntimeError("down")):
            assert la._jira_rest_put("issue/A-1", {}) == {"ok": False, "status": 0, "error": "down"}

    def test_verify_links_and_existing_remote_links(self, monkeypatch):
        with patch.object(la, "_jira_rest_get", return_value=None):
            assert la._verify_link_exists("A-1", "B-1") is True
        with patch.object(
            la, "_jira_rest_get", return_value={"fields": {"issuelinks": [{"inwardIssue": {"key": "B-1"}}]}}
        ):
            assert la._verify_link_exists("A-1", "B-1") is True
        with patch.object(
            la, "_jira_rest_get", return_value={"fields": {"issuelinks": [{"outwardIssue": {"key": "C-1"}}]}}
        ):
            assert la._verify_link_exists("A-1", "B-1") is False
        with patch.object(la, "_jira_auth", return_value=None):
            assert la._get_existing_remote_links("A-1") == []
        with (
            patch.object(la, "_jira_auth", return_value=("u", "a")),
            patch("link_artifacts.urllib.request.urlopen", return_value=Response(b'[{"id": 1}]')),
        ):
            assert la._get_existing_remote_links("A-1") == [{"id": 1}]
        with (
            patch.object(la, "_jira_auth", return_value=("u", "a")),
            patch("link_artifacts.urllib.request.urlopen", side_effect=RuntimeError("down")),
        ):
            assert la._get_existing_remote_links("A-1") == []


class TestAddLabelDryRun:
    def test_dry_run_returns_required_labels(self):
        result = la.add_label("PSX-456", dry_run=True)
        assert result == {
            "status": "dry_run",
            "ticket_key": "PSX-456",
            "labels": [la.PROVENANCE_LABEL, la.VIOLATION_LABEL],
        }


class TestLiveTicketOperations:
    def test_remote_link_no_token_existing_success_non_success_and_failure(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        assert la.add_remote_link("A-1", "url", "title")["status"] == "skipped_no_token"
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        with patch.object(la, "_get_existing_remote_links", return_value=[{"object": {"url": "url"}}]):
            assert la.add_remote_link("A-1", "url", "title")["status"] == "remote_link_already_exists"
        with (
            patch.object(la, "_get_existing_remote_links", return_value=[{"object": {"url": "other"}}]),
            patch("link_artifacts.urllib.request.urlopen", return_value=Response(status=201)),
        ):
            assert la.add_remote_link("A-1", "url", "title")["status"] == "remote_link_added"
        with (
            patch.object(la, "_get_existing_remote_links", return_value=[]),
            patch("link_artifacts.urllib.request.urlopen", return_value=Response(status=202)),
        ):
            assert la.add_remote_link("A-1", "url", "title")["status"] == "remote_link_failed"
        with (
            patch.object(la, "_get_existing_remote_links", return_value=[]),
            patch("link_artifacts.urllib.request.urlopen", side_effect=RuntimeError("down")),
        ):
            assert la.add_remote_link("A-1", "url", "title")["status"] == "remote_link_failed"

    def test_labels_all_paths(self):
        with patch.object(
            la, "_jira_rest_get", return_value={"fields": {"labels": [la.PROVENANCE_LABEL, la.VIOLATION_LABEL]}}
        ):
            assert la.add_label("A-1")["status"] == "label_already_present"
        with (
            patch.object(la, "_jira_rest_get", return_value=None),
            patch.object(la, "_jira_rest_put", return_value={"ok": True}) as put,
        ):
            result = la.add_label("A-1")
            assert result["status"] == "label_added"
            assert set(result["labels"]) == {la.PROVENANCE_LABEL, la.VIOLATION_LABEL}
            put.assert_called_once()
        with (
            patch.object(la, "_jira_rest_get", return_value={"fields": {"labels": ["old"]}}),
            patch.object(la, "_jira_rest_put", return_value={"ok": False}),
            patch.object(la.jira_ops, "update_issue", return_value={}),
        ):
            assert la.add_label("A-1")["status"] == "label_added"
        with (
            patch.object(la, "_jira_rest_get", return_value={"fields": {"labels": []}}),
            patch.object(la, "_jira_rest_put", return_value={"ok": False}),
            patch.object(la.jira_ops, "update_issue", return_value={"error": "nope"}),
        ):
            assert la.add_label("A-1") == {"status": "label_failed", "ticket_key": "A-1", "error": "nope"}

    def test_comments_and_comment_operation(self):
        with patch.object(la, "_jira_auth", return_value=None):
            assert la._get_existing_comments("A-1") == []
        data = {"comments": [{"body": {"content": [{"content": [{"text": "hello"}]}]}}]}
        with (
            patch.object(la, "_jira_auth", return_value=("u", "a")),
            patch("link_artifacts.urllib.request.urlopen", return_value=Response(json.dumps(data).encode())),
        ):
            assert la._get_existing_comments("A-1") == ["hello"]
        with (
            patch.object(la, "_jira_auth", return_value=("u", "a")),
            patch("link_artifacts.urllib.request.urlopen", side_effect=RuntimeError("down")),
        ):
            assert la._get_existing_comments("A-1") == []
        with patch.object(la, "_get_existing_comments", return_value=["contains https://mr"]):
            assert la.comment_on_ticket("A-1", "https://mr")["status"] == "comment_already_exists"
        with (
            patch.object(la, "_get_existing_comments", return_value=["different"]),
            patch.object(la.jira_ops, "add_comment", return_value={"ok": True}),
        ):
            assert la.comment_on_ticket("A-1", "https://mr")["status"] == "commented"
        with (
            patch.object(la, "_get_existing_comments", return_value=[]),
            patch.object(la.jira_ops, "add_comment", return_value={"ok": False, "error": "nope"}),
        ):
            assert la.comment_on_ticket("A-1", "https://mr") == {
                "status": "failed",
                "ticket_key": "A-1",
                "error": "nope",
            }

    def test_ensure_and_delete_links(self):
        with patch.object(la, "_verify_link_exists", return_value=True):
            assert la.ensure_link("A-1", "B-1")["status"] == "link_exists"
        with (
            patch.object(la, "_verify_link_exists", side_effect=[False, True]),
            patch.object(la.jira_ops, "link_issues", return_value={"ok": True}),
            patch("time.sleep") as sleep,
        ):
            assert la.ensure_link("A-1", "B-1")["status"] == "linked"
            sleep.assert_called_once_with(1)
        with (
            patch.object(la, "_verify_link_exists", side_effect=[False, False]),
            patch.object(la.jira_ops, "link_issues", return_value={"ok": True}),
            patch("time.sleep"),
        ):
            assert la.ensure_link("A-1", "B-1")["status"] == "link_unverified"
        with (
            patch.object(la, "_verify_link_exists", return_value=False),
            patch.object(la.jira_ops, "link_issues", return_value={"ok": False, "error": "already exists"}),
        ):
            assert la.ensure_link("A-1", "B-1")["status"] == "link_exists"
        with (
            patch.object(la, "_verify_link_exists", return_value=False),
            patch.object(la.jira_ops, "link_issues", return_value={"ok": False, "error": "boom"}),
        ):
            assert la.ensure_link("A-1", "B-1")["status"] == "link_failed"
        assert la.delete_link("A-1", "B-1", dry_run=True)["status"] == "dry_run"
        with patch.object(la, "_jira_rest_get", return_value=None):
            assert la.delete_link("A-1", "B-1")["status"] == "failed"
        links = {"fields": {"issuelinks": [{"id": 4, "outwardIssue": {"key": "C-1"}, "type": {"name": "Blocks"}}]}}
        with patch.object(la, "_jira_rest_get", return_value=links):
            assert la.delete_link("A-1", "B-1")["status"] == "not_found"
            assert la.delete_link("A-1", "C-1", link_type="Related")["status"] == "not_found"
        with (
            patch.object(la, "_jira_rest_get", return_value=links),
            patch.object(la.jira_ops, "delete_issue_link", return_value={"ok": True}),
        ):
            assert la.delete_link("A-1", "C-1", link_type="Blocks")["status"] == "deleted"
        with (
            patch.object(la, "_jira_rest_get", return_value=links),
            patch.object(la.jira_ops, "delete_issue_link", return_value={"ok": False, "error": "nope"}),
        ):
            assert la.delete_link("A-1", "C-1")["status"] == "failed"


class TestCommentOnTicketDryRun:
    def test_dry_run_includes_mr_url_and_provenance(self):
        mr_url = "https://gitlab.example.com/mr/99"
        with (
            patch("link_artifacts.getpass.getuser", return_value="user"),
            patch("link_artifacts.platform.node", return_value="host"),
        ):
            result = la.comment_on_ticket("RHOAIENG-789", mr_url, dry_run=True)
        assert result["status"] == "dry_run"
        assert result["ticket_key"] == "RHOAIENG-789"
        assert mr_url in result["comment"]
        assert la.PROVENANCE_REPO in result["comment"]


class TestEnsureLinkDryRun:
    def test_dry_run_returns_link_details(self):
        result = la.ensure_link("RHOAIENG-100", "PSX-200", link_type="Blocks", dry_run=True)
        assert result == {
            "status": "dry_run",
            "from": "RHOAIENG-100",
            "to": "PSX-200",
            "link_type": "Blocks",
        }


class TestLinkAllDryRun:
    def test_link_all_orchestrates_all_steps(self):
        mr_url = "https://gitlab.example.com/releng/konflux-release-data/-/merge_requests/18281"
        rhoaieng_url = "https://redhat.atlassian.net/browse/RHOAIENG-62569"
        psx_url = "https://redhat.atlassian.net/browse/PSX-1042"

        result = la.link_all(
            mr_url=mr_url,
            rhoaieng_url=rhoaieng_url,
            psx_url=psx_url,
            link_to="RHAISTRAT-576",
            related_psx="PSX-999",
            mr_title="Exception MR rhoai-3.3",
            dry_run=True,
        )

        assert result["status"] == "completed"
        assert result["failures"] == []
        assert result["warnings"] == []

        statuses = [r["status"] for r in result["results"]]
        # Two tickets × (remote link + comment + label) = 6, plus 5 ensure_link calls
        assert statuses.count("dry_run") == 11
        assert len(result["results"]) == 11

        dry_run_results = [r for r in result["results"] if r["status"] == "dry_run"]
        remote_links = [r for r in dry_run_results if "remote_link" in r]
        assert len(remote_links) == 2
        assert all(r["remote_link"] == mr_url for r in remote_links)

        link_ops = [r for r in dry_run_results if "link_type" in r]
        assert any(
            r["from"] == "RHOAIENG-62569" and r["to"] == "PSX-1042" and r["link_type"] == "Blocks" for r in link_ops
        )
        assert any(r["from"] == "RHOAIENG-62569" and r["to"] == "RHAISTRAT-576" for r in link_ops)
        assert any(r["from"] == "PSX-1042" and r["to"] == "PSX-999" for r in link_ops)


class TestThreeTicketLinking:
    """Tests for the three-ticket model linking behavior."""

    def test_three_ticket_links(self):
        mr_url = "https://gitlab.example.com/-/merge_requests/100"
        result = la.link_all(
            mr_url=mr_url,
            violation_jira_url="https://redhat.atlassian.net/browse/RHOAIENG-100",
            remediation_jira_url="https://redhat.atlassian.net/browse/RHOAIENG-101",
            approval_jira_url="https://redhat.atlassian.net/browse/RHOAIENG-102",
            psx_url="https://redhat.atlassian.net/browse/PSX-200",
            dry_run=True,
        )
        assert result["status"] == "completed"

        link_ops = [r for r in result["results"] if "link_type" in r]
        # violation -> remediation (Related)
        assert any(
            r["from"] == "RHOAIENG-100" and r["to"] == "RHOAIENG-101" and r["link_type"] == "Related" for r in link_ops
        )
        # violation -> approval (Related)
        assert any(
            r["from"] == "RHOAIENG-100" and r["to"] == "RHOAIENG-102" and r["link_type"] == "Related" for r in link_ops
        )
        # approval -> psx (Blocks)
        assert any(
            r["from"] == "RHOAIENG-102" and r["to"] == "PSX-200" and r["link_type"] == "Blocks" for r in link_ops
        )

    def test_stage_no_approval_links_violation_to_psx(self):
        mr_url = "https://gitlab.example.com/-/merge_requests/101"
        result = la.link_all(
            mr_url=mr_url,
            violation_jira_url="https://redhat.atlassian.net/browse/RHOAIENG-100",
            remediation_jira_url="https://redhat.atlassian.net/browse/RHOAIENG-101",
            dry_run=True,
        )
        assert result["status"] == "completed"

        link_ops = [r for r in result["results"] if "link_type" in r]
        assert any(
            r["from"] == "RHOAIENG-100" and r["to"] == "RHOAIENG-101" and r["link_type"] == "Related" for r in link_ops
        )
        # No approval links
        assert not any(r.get("link_type") == "Blocks" for r in link_ops)

    def test_all_tickets_get_remote_link_and_comment_and_label(self):
        mr_url = "https://gitlab.example.com/-/merge_requests/102"
        result = la.link_all(
            mr_url=mr_url,
            violation_jira_url="https://redhat.atlassian.net/browse/RHOAIENG-100",
            remediation_jira_url="https://redhat.atlassian.net/browse/RHOAIENG-101",
            approval_jira_url="https://redhat.atlassian.net/browse/RHOAIENG-102",
            dry_run=True,
        )
        remote_links = [r for r in result["results"] if "remote_link" in r]
        assert len(remote_links) == 3  # One per ticket


class TestRemainingBranches:
    @pytest.mark.parametrize(
        ("url", "title", "expected"),
        [
            ("https://gitlab/x/merge_requests/42", None, "Conforma Exception MR !42"),
            ("https://gitlab/x/other", None, "Conforma Exception MR"),
            ("https://gitlab/x/merge_requests/42", "Custom", "Custom"),
        ],
    )
    def test_title_and_key_helpers(self, url, title, expected):
        assert la._derive_mr_link_title(url, title) == expected
        assert la._extract_key("https://jira/browse/RHOAIENG-42") == "RHOAIENG-42"
        assert la._extract_key("not-a-ticket") is None

    def test_link_all_skips_invalid_url_and_reports_failures_and_warnings(self):
        with (
            patch.object(la, "add_remote_link", return_value={"status": "failed"}),
            patch.object(la, "comment_on_ticket", return_value={"status": "commented"}),
            patch.object(la, "add_label", return_value={"status": "label_added"}),
            patch.object(la, "ensure_link", return_value={"status": "link_unverified"}),
        ):
            result = la.link_all(
                "mr",
                violation_jira_url="invalid",
                remediation_jira_url="https://jira/RHOAIENG-2",
                psx_url="https://jira/PSX-3",
                link_to="RHAI-4",
                related_psx="PSX-5",
            )
        assert result["status"] == "partial_failure"
        assert len(result["failures"]) == 2
        assert all(item == {"status": "failed"} for item in result["failures"])
        assert len(result["warnings"]) == 3
        assert all(item == {"status": "link_unverified"} for item in result["warnings"])
        assert la.link_all("mr", related_psx="https://invalid")["status"] == "completed"

    def test_link_all_deduplicates_same_keys_and_supports_key_inputs(self):
        with (
            patch.object(la, "add_remote_link", return_value={"status": "dry_run"}),
            patch.object(la, "comment_on_ticket", return_value={"status": "dry_run"}),
            patch.object(la, "add_label", return_value={"status": "dry_run"}),
            patch.object(la, "ensure_link", return_value={"status": "dry_run"}) as ensure,
        ):
            result = la.link_all(
                "mr",
                violation_jira_url="https://jira/RHOAIENG-1",
                remediation_jira_url="https://jira/RHOAIENG-1",
                approval_jira_url="https://jira/RHOAIENG-1",
                psx_url="https://jira/PSX-1",
                link_to="RHAI-2",
                related_psx="PSX-1",
                dry_run=True,
            )
        assert result["status"] == "completed"
        assert ensure.call_count == 6

    def test_parse_args_and_main(self, monkeypatch, capsys):
        monkeypatch.setattr(
            "sys.argv",
            [
                "link_artifacts.py",
                "--mr-url",
                "mr",
                "--prodsec-ticket-url",
                "https://jira/PSX-1",
                "--psx-url",
                "https://jira/PSX-2",
                "--dry-run",
            ],
        )
        args = la.parse_args()
        assert isinstance(args, argparse.Namespace)
        assert args.prodsec_ticket_url.endswith("PSX-1")
        with (
            patch.object(la, "parse_args", return_value=args),
            patch.object(la, "link_all", return_value={"status": "completed"}),
        ):
            assert la.main() == 0
        assert json.loads(capsys.readouterr().out) == {"status": "completed"}
        with (
            patch.object(la, "parse_args", return_value=args),
            patch.object(la, "link_all", return_value={"status": "partial_failure"}),
        ):
            assert la.main() == 1

    def test_script_entrypoint(self, monkeypatch):
        monkeypatch.setattr("sys.argv", ["link_artifacts.py", "--mr-url", "mr", "--dry-run"])
        with pytest.raises(SystemExit) as raised:
            import runpy

            runpy.run_path(la.__file__, run_name="__main__")
        assert raised.value.code == 0
