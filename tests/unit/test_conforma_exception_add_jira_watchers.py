"""Tests for conforma-exception add_jira_watchers.py."""

from __future__ import annotations

import argparse
import base64
import json
import runpy
import urllib.error
import urllib.request
from unittest.mock import patch

import pytest

import add_jira_watchers


WATCHER_ACCOUNT = {
    "accountId": "abc123",
    "displayName": "Jane Doe",
    "emailAddress": "jane@redhat.com",
}


class TestResolveWatchers:
    def test_resolves_display_names(self):
        with patch.object(
            add_jira_watchers,
            "_search_user",
            side_effect=[
                {"accountId": "abc123", "displayName": "Jane Doe", "emailAddress": "jane@redhat.com"},
                {"accountId": "def456", "displayName": "John Smith", "emailAddress": "john@redhat.com"},
            ],
        ):
            result = add_jira_watchers.resolve_watchers(["Jane Doe", "John Smith"])

        assert len(result["resolved"]) == 2
        assert result["not_found"] == []
        assert result["resolved"][0]["accountId"] == "abc123"

    def test_reports_not_found_names(self):
        with patch.object(
            add_jira_watchers,
            "_search_user",
            side_effect=[
                {"accountId": "abc123", "displayName": "Jane Doe", "emailAddress": "jane@redhat.com"},
                None,
            ],
        ):
            result = add_jira_watchers.resolve_watchers(["Jane Doe", "Unknown Person"])

        assert len(result["resolved"]) == 1
        assert result["not_found"] == ["Unknown Person"]


class TestAddWatchersToTicket:
    def test_standard_api_adds_watcher(self):
        with (
            patch.object(add_jira_watchers, "_get_standard_watchers", return_value=set()),
            patch.object(add_jira_watchers, "_jira_post", return_value={"ok": True, "status": 204, "error": ""}),
        ):
            result = add_jira_watchers.add_watchers_to_ticket(
                "RHOAIENG-12345",
                [WATCHER_ACCOUNT],
            )

        assert result["method"] == "standard_api"
        assert result["status"] == "updated"
        assert result["added"] == ["Jane Doe"]

    def test_standard_api_skips_existing_watcher(self):
        with patch.object(add_jira_watchers, "_get_standard_watchers", return_value={"abc123"}):
            result = add_jira_watchers.add_watchers_to_ticket(
                "RHOAIENG-12345",
                [WATCHER_ACCOUNT],
            )

        assert result["status"] == "no_change"
        assert result["already_present"] == ["Jane Doe"]
        assert result["added"] == []

    def test_custom_field_path_for_psx(self):
        issue = {
            "fields": {
                "customfield_10705": [],
                "reporter": {"displayName": "Reporter"},
                "assignee": {"displayName": "Assignee"},
            }
        }
        with (
            patch.object(add_jira_watchers, "_jira_get", return_value=issue),
            patch.object(add_jira_watchers, "_jira_put", return_value={"ok": True, "status": 204, "error": ""}),
        ):
            result = add_jira_watchers.add_watchers_to_ticket(
                "PSX-1040",
                [WATCHER_ACCOUNT],
            )

        assert result["method"] == "custom_field"
        assert result["status"] == "updated"
        assert result["added"] == ["Jane Doe"]

    def test_dry_run_standard_api(self):
        with (
            patch.object(add_jira_watchers, "_get_standard_watchers", return_value=set()),
            patch.object(add_jira_watchers, "_jira_post") as mock_post,
        ):
            result = add_jira_watchers.add_watchers_to_ticket(
                "RHOAIENG-99999",
                [WATCHER_ACCOUNT],
                dry_run=True,
            )

        assert result["status"] == "dry_run"
        assert result["would_add"] == ["Jane Doe"]
        mock_post.assert_not_called()


class TestAddWatchersToTickets:
    def test_batch_adds_to_multiple_tickets(self):
        ticket_result = {
            "ticket_key": "RHOAIENG-1",
            "method": "standard_api",
            "status": "updated",
            "added": ["Jane Doe"],
            "already_present": [],
            "errors": [],
        }
        with (
            patch.object(
                add_jira_watchers,
                "resolve_watchers",
                return_value={"resolved": [WATCHER_ACCOUNT], "not_found": []},
            ),
            patch.object(add_jira_watchers, "add_watchers_to_ticket", return_value=ticket_result) as mock_add,
        ):
            result = add_jira_watchers.add_watchers_to_tickets(
                ["RHOAIENG-1", "RHOAIENG-2"],
                ["Jane Doe"],
            )

        assert result["status"] == "completed"
        assert result["summary"]["total"] == 2
        assert result["summary"]["updated"] == 2
        assert mock_add.call_count == 2

    def test_error_when_user_not_found(self):
        with patch.object(
            add_jira_watchers,
            "resolve_watchers",
            return_value={"resolved": [], "not_found": ["Nobody Here"]},
        ):
            result = add_jira_watchers.add_watchers_to_tickets(
                ["RHOAIENG-1"],
                ["Nobody Here"],
            )

        assert result["status"] == "error"
        assert "Nobody Here" in result["error"]
        assert result["tickets"] == []

    def test_error_when_no_names_provided(self):
        result = add_jira_watchers.add_watchers_to_tickets(
            ["RHOAIENG-1"],
            None,
            auto_discover=False,
        )

        assert result["status"] == "error"
        assert "No watcher names" in result["error"]

    def test_auto_discover_merges_team_members(self):
        with (
            patch.object(
                add_jira_watchers,
                "discover_team",
                return_value={
                    "members": [{"displayName": "Team Member", "accountId": "team1"}],
                    "caller": {"displayName": "Me"},
                    "groups_checked": [],
                    "errors": [],
                },
            ),
            patch.object(
                add_jira_watchers,
                "resolve_watchers",
                return_value={
                    "resolved": [
                        WATCHER_ACCOUNT,
                        {"accountId": "team1", "displayName": "Team Member", "emailAddress": ""},
                    ],
                    "not_found": [],
                },
            ),
            patch.object(
                add_jira_watchers,
                "add_watchers_to_ticket",
                return_value={"status": "updated", "added": ["Jane Doe", "Team Member"]},
            ),
        ):
            result = add_jira_watchers.add_watchers_to_tickets(
                ["RHOAIENG-1"],
                ["Jane Doe"],
                auto_discover=True,
            )

        assert result["status"] == "completed"
        assert result["team_discovery"]["members_discovered"] == 1
        assert "Team Member" in result["watchers_added"]


class _Response:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


class TestRestHelpers:
    def test_auth_requires_both_credentials(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        assert add_jira_watchers._jira_auth() is None

        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        assert add_jira_watchers._jira_auth() is None

        monkeypatch.setenv("JIRA_EMAIL", "jane@example.com")
        email, value = add_jira_watchers._jira_auth()
        assert email == "jane@example.com"
        assert base64.b64decode(value).decode() == "jane@example.com:token"

    def test_get_returns_none_without_auth_and_on_request_error(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        assert add_jira_watchers._jira_get("myself") is None

        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "jane@example.com")
        with patch("urllib.request.urlopen", side_effect=OSError("offline")):
            assert add_jira_watchers._jira_get("myself") is None

    def test_get_returns_json(self, monkeypatch):
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "jane@example.com")
        with patch("urllib.request.urlopen", return_value=_Response({"ok": True})):
            assert add_jira_watchers._jira_get("myself") == {"ok": True}

    def test_put_and_post_cover_auth_http_and_generic_errors(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        assert add_jira_watchers._jira_put("issue/X", {})["status"] == 0
        assert add_jira_watchers._jira_post("issue/X", "abc")["status"] == 0

        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "jane@example.com")
        http_error = urllib.error.HTTPError(
            "https://example.test", 400, "bad", {}, __import__("io").BytesIO(b"cannot be set")
        )
        with patch("urllib.request.urlopen", side_effect=http_error):
            assert add_jira_watchers._jira_put("issue/X", {}) == {
                "ok": False,
                "status": 400,
                "error": "cannot be set",
            }
        bad_http_error = urllib.error.HTTPError(
            "https://example.test", 500, "bad", {}, _BrokenBody()
        )
        with patch("urllib.request.urlopen", side_effect=bad_http_error):
            assert add_jira_watchers._jira_put("issue/X", {}) == {
                "ok": False,
                "status": 500,
                "error": "",
            }
            bad_http_error = urllib.error.HTTPError(
                "https://example.test", 500, "bad", {}, _BrokenBody()
            )
            with patch("urllib.request.urlopen", side_effect=bad_http_error):
                assert add_jira_watchers._jira_post("issue/X", {})["error"] == ""
        with patch("urllib.request.urlopen", side_effect=OSError("offline")):
            assert add_jira_watchers._jira_put("issue/X", {})["error"] == "offline"
            assert add_jira_watchers._jira_post("issue/X", {})["error"] == "offline"

        with patch("urllib.request.urlopen", return_value=_Response({}, status=201)):
            assert add_jira_watchers._jira_put("issue/X", {})["ok"] is False
            assert add_jira_watchers._jira_post("issue/X", {})["ok"] is False
        with patch("urllib.request.urlopen", return_value=_Response({}, status=204)):
            assert add_jira_watchers._jira_put("issue/X", {})["ok"] is True
            assert add_jira_watchers._jira_post("issue/X", {})["ok"] is True


class TestPrivateHelpers:
    def test_search_user_and_project_helpers(self):
        with patch.object(add_jira_watchers.jira_ops, "search_user", return_value={"found": False}):
            assert add_jira_watchers._search_user("Nobody") is None
        with patch.object(add_jira_watchers.jira_ops, "search_user", side_effect=RuntimeError("bad")):
            assert add_jira_watchers._search_user("Nobody") is None
        with patch.object(
            add_jira_watchers.jira_ops,
            "search_user",
            return_value={"found": True, "account_id": "a", "display_name": "A"},
        ):
            assert add_jira_watchers._search_user("A") == {
                "accountId": "a",
                "displayName": "A",
                "emailAddress": "",
            }
        add_jira_watchers._ensure_jira_env()
        assert add_jira_watchers._project_from_key("ABC-123") == "ABC"

    def test_standard_watcher_error_paths(self):
        with patch.object(add_jira_watchers, "_jira_get", return_value=None):
            assert add_jira_watchers._get_standard_watchers("X-1") is None
        with patch.object(add_jira_watchers, "_jira_get", return_value={"watchers": [{"accountId": "a"}, {}]}):
            assert add_jira_watchers._get_standard_watchers("X-1") == {"a", ""}

        with patch.object(add_jira_watchers, "_get_standard_watchers", return_value=None):
            result = add_jira_watchers._add_via_standard_api("X-1", [WATCHER_ACCOUNT], dry_run=False)
        assert result["status"] == "error"

        with (
            patch.object(add_jira_watchers, "_get_standard_watchers", return_value=set()),
            patch.object(
                add_jira_watchers,
                "_jira_post",
                side_effect=[
                    {"ok": False, "status": 403, "error": "does not have permission"},
                    {"ok": False, "status": 500, "error": "broken"},
                ],
            ),
        ):
            result = add_jira_watchers._add_via_standard_api(
                "X-1",
                [WATCHER_ACCOUNT, {"accountId": "b", "displayName": "John", "emailAddress": ""}],
                dry_run=False,
            )
        assert result["status"] == "error"
        assert "lacks view permission" in result["errors"][0]
        assert "HTTP 500" in result["errors"][1]

    def test_custom_field_error_and_no_change_paths(self):
        with patch.object(add_jira_watchers, "_jira_get", return_value=None):
            assert add_jira_watchers._add_via_custom_field("PSX-1", [WATCHER_ACCOUNT], dry_run=False)["status"] == "error"

        issue = {"fields": {"customfield_10705": [{"accountId": "abc123"}]}}
        with patch.object(add_jira_watchers, "_jira_get", return_value=issue):
            result = add_jira_watchers._add_via_custom_field("PSX-1", [WATCHER_ACCOUNT], dry_run=False)
        assert result["status"] == "no_change"
        assert result["reporter"] == "unknown"
        assert result["assignee"] == "unassigned"

        issue["fields"]["customfield_10705"] = []
        with patch.object(add_jira_watchers, "_jira_get", return_value=issue):
            result = add_jira_watchers._add_via_custom_field("PSX-1", [WATCHER_ACCOUNT], dry_run=True)
        assert result["status"] == "dry_run"

        with (
            patch.object(add_jira_watchers, "_jira_get", return_value=issue),
            patch.object(add_jira_watchers, "_jira_put", return_value={"ok": False, "status": 400, "error": "CANNOT BE SET"}),
        ):
            result = add_jira_watchers._add_via_custom_field("PSX-1", [WATCHER_ACCOUNT], dry_run=False)
        assert result["status"] == "error"
        assert "Field not editable" in result["errors"][0]

        with (
            patch.object(add_jira_watchers, "_jira_get", return_value=issue),
            patch.object(add_jira_watchers, "_jira_put", return_value={"ok": False, "status": 500, "error": "broken"}),
        ):
            result = add_jira_watchers._add_via_custom_field("PSX-1", [WATCHER_ACCOUNT], dry_run=False)
        assert result["errors"] == ["HTTP 500: broken"]


class TestDiscoverTeam:
    def test_requires_auth(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        result = add_jira_watchers.discover_team()
        assert result["caller"] is None
        assert result["errors"]

    def test_myself_and_groups_errors(self, monkeypatch):
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "jane@example.com")
        with patch("urllib.request.urlopen", side_effect=OSError("myself down")):
            assert "myself down" in add_jira_watchers.discover_team()["errors"][0]

        responses = [_Response({"accountId": "caller", "displayName": "Me"})]
        with patch("urllib.request.urlopen", side_effect=responses + [OSError("groups down")]):
            result = add_jira_watchers.discover_team()
        assert result["caller"]["accountId"] == "caller"
        assert "groups down" in result["errors"][0]

    def test_empty_groups_and_group_probe_and_pagination(self, monkeypatch):
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "jane@example.com")
        with patch("urllib.request.urlopen", side_effect=[_Response({"accountId": "caller"}), _Response([])]):
            assert add_jira_watchers.discover_team()["members"] == []

        responses = [
            _Response({"accountId": "caller", "displayName": "Me", "emailAddress": "m@example.com"}),
            _Response([{"name": "big"}, {"name": "small"}, {}]),
            _Response({"total": 101}),
            OSError("probe failed"),
        ]
        with patch("urllib.request.urlopen", side_effect=responses):
            result = add_jira_watchers.discover_team()
        assert result["groups_checked"] == [
            {"name": "big", "size": 101, "included": False},
            {"name": "small", "size": -1, "included": False},
        ]

        responses = [
            _Response({"accountId": "caller"}),
            _Response([{"name": "team"}]),
            _Response({"total": 2}),
            _Response({"values": [{"accountId": "caller", "displayName": "Me"}, {"accountId": "b", "displayName": "B"}], "isLast": False}),
            _Response({"values": [{"accountId": "b", "displayName": "B"}, {"accountId": "a", "displayName": "A"}], "isLast": True}),
        ]
        with patch("urllib.request.urlopen", side_effect=responses):
            result = add_jira_watchers.discover_team()
        assert [member["accountId"] for member in result["members"]] == ["a", "b"]

        responses = [_Response({"accountId": "caller"}), _Response([{"name": "team"}]), _Response({"total": 1}), OSError("members down")]
        with patch("urllib.request.urlopen", side_effect=responses):
            result = add_jira_watchers.discover_team()
        assert result["members"] == []

        responses = [_Response({"accountId": "caller"}), _Response([{"name": "team"}]), _Response({"total": 1}), _Response({"values": []})]
        with patch("urllib.request.urlopen", side_effect=responses):
            assert add_jira_watchers.discover_team()["members"] == []


class _BrokenBody:
    def read(self):
        raise OSError("body unavailable")

    def close(self):
        pass


class TestCliAndBatchEdges:
    def test_parse_args(self, monkeypatch):
        monkeypatch.setattr(
            "sys.argv",
            ["add_jira_watchers.py", "--tickets", "A-1", "--watchers", "Jane", "--auto-discover", "--dry-run"],
        )
        args = add_jira_watchers.parse_args()
        assert args.tickets == "A-1"
        assert args.watchers == "Jane"
        assert args.auto_discover is True
        assert args.dry_run is True

    def test_batch_ignores_duplicate_discovered_name_and_counts_all_statuses(self):
        with (
            patch.object(
                add_jira_watchers,
                "discover_team",
                return_value={"members": [{"displayName": "Jane Doe"}, {"displayName": "Team"}], "caller": None, "groups_checked": []},
            ),
            patch.object(
                add_jira_watchers,
                "resolve_watchers",
                return_value={"resolved": [WATCHER_ACCOUNT], "not_found": []},
            ) as resolve,
            patch.object(
                add_jira_watchers,
                "add_watchers_to_ticket",
                side_effect=[
                    {"status": "updated"},
                    {"status": "no_change"},
                    {"status": "dry_run"},
                    {"status": "error"},
                    {"status": "other"},
                ],
            ),
        ):
            result = add_jira_watchers.add_watchers_to_tickets(
                ["A-1", "A-2", "A-3", "A-4", "A-5"],
                ["Jane Doe"],
                auto_discover=True,
            )
        assert resolve.call_args.args[0] == ["Jane Doe", "Team"]
        assert result["summary"] == {"total": 5, "updated": 1, "no_change": 1, "dry_run": 1, "errors": 1}

    def test_parse_args_and_main_validation_and_status(self, capsys):
        with patch.object(add_jira_watchers, "parse_args", return_value=argparse.Namespace(tickets=" , ", watchers=None, auto_discover=False, dry_run=False)):
            assert add_jira_watchers.main() == 1
        assert "No ticket keys" in capsys.readouterr().out

        with patch.object(add_jira_watchers, "parse_args", return_value=argparse.Namespace(tickets="A-1", watchers=" , ", auto_discover=False, dry_run=False)):
            assert add_jira_watchers.main() == 1
        assert "Provide --watchers" in capsys.readouterr().out

        with (
            patch.object(add_jira_watchers, "parse_args", return_value=argparse.Namespace(tickets=" A-1, A-2 ", watchers=" Jane, John ", auto_discover=True, dry_run=True)),
            patch.object(add_jira_watchers, "add_watchers_to_tickets", return_value={"summary": {"errors": 0}}) as add,
        ):
            assert add_jira_watchers.main() == 0
        assert add.call_args.args == (["A-1", "A-2"], ["Jane", "John"])
        assert '"errors": 0' in capsys.readouterr().out

        with (
            patch.object(add_jira_watchers, "parse_args", return_value=argparse.Namespace(tickets="A-1", watchers="Jane", auto_discover=False, dry_run=False)),
            patch.object(add_jira_watchers, "add_watchers_to_tickets", return_value={"summary": {"errors": 1}}),
        ):
            assert add_jira_watchers.main() == 1

    def test_module_entrypoint_exits_with_validation_error(self, monkeypatch):
        monkeypatch.setattr("sys.argv", ["add_jira_watchers.py", "--tickets", ",", "--watchers", "Jane"])
        with pytest.raises(SystemExit) as error:
            runpy.run_path(
                "skills/conforma-exception/scripts/add_jira_watchers.py",
                run_name="__main__",
            )
        assert error.value.code == 1
