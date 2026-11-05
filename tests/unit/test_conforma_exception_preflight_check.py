"""Tests for conforma-exception preflight_check.py."""

from __future__ import annotations

import json
import runpy
import sys
import urllib.request
from unittest.mock import MagicMock

import pytest

import preflight_check as mod


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def test_ticket_and_rule_helpers_cover_all_patterns():
    assert mod._extract_ticket_key("https://jira/RHOAIENG-7") == "RHOAIENG-7"
    assert mod._extract_ticket_key("no-key") is None
    cases = {
        "rpm_signature.allowed:ABCdef12": "rpm_signature.allowed:ABCdef12",
        "signed with ABCdef1234567890": "rpm_signature.allowed:ABCdef1234567890",
        "signing key 1234567890abcdef": "rpm_signature.allowed:1234567890abcdef",
        "hermetic_task.build": "hermetic_task.build",
        "schedule.nightly": "schedule.nightly",
        "test.foo:bar": "test.foo:bar",
        "nothing": None,
    }
    for summary, expected in cases.items():
        assert mod._extract_rule_from_summary(summary) == expected


def test_fetch_ticket_errors_warning_and_rule(monkeypatch):
    assert mod.fetch_rhoaieng_ticket("bad") == {"error": "Cannot extract ticket key from: bad"}
    monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *_args, **_kwargs: {"error": "offline"})
    assert mod.fetch_rhoaieng_ticket("RHOAIENG-1") == {"error": "Cannot fetch RHOAIENG-1: offline"}
    monkeypatch.setattr(
        mod.jira_ops,
        "get_issue",
        lambda *_args, **_kwargs: {
            "summary": "signed with abcdef1234567890",
            "issue_type": "Task",
            "priority": "Major",
            "status": "Open",
            "labels": ["x"],
        },
    )
    result = mod.fetch_rhoaieng_ticket("https://jira/RHOAIENG-2")
    assert result["detected_rule"] == "rpm_signature.allowed:abcdef1234567890"
    assert "type_warning" in result
    monkeypatch.setattr(
        mod.jira_ops,
        "get_issue",
        lambda *_args, **_kwargs: {"summary": "ordinary summary", "issue_type": "Bug", "priority": "Blocker"},
    )
    assert "type_warning" not in mod.fetch_rhoaieng_ticket("RHOAIENG-9")


def test_search_and_duplicate_ticket_queries_deduplicate(monkeypatch):
    issues = {"issues": [{"key": "PSX-1", "summary": "one"}, {"key": "PSX-1", "summary": "dup"}]}
    monkeypatch.setattr(mod.jira_ops, "search_issues", lambda *_args, **_kwargs: issues)
    assert mod.search_related_psx("family:rule") == [{"key": "PSX-1", "summary_fragment": "one"}]
    assert mod.check_duplicate_psx_tickets("family:rule", ["rhoai-1"]) == [{"key": "PSX-1"}]
    monkeypatch.setattr(mod.jira_ops, "search_issues", lambda *_args, **_kwargs: {})
    assert mod.search_related_psx("plain") == []
    assert mod.check_duplicate_psx_tickets("plain", []) == []


def test_approval_status_and_comment_search(monkeypatch):
    assert mod.check_rhoaieng_approval_status("bad")["approved"] is False
    monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *_args, **_kwargs: {"error": "down"})
    assert "Cannot fetch" in mod.check_rhoaieng_approval_status("RHOAIENG-3")["reason"]
    monkeypatch.setattr(
        mod.jira_ops, "get_issue", lambda *_args, **_kwargs: {"status": "Closed", "resolution": "Fixed"}
    )
    approved = mod.check_rhoaieng_approval_status("RHOAIENG-4")
    assert approved["approved"] is True and approved["approval_comment"] is None
    monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *_args, **_kwargs: {"status": "Open", "resolution": None})
    monkeypatch.setattr(mod.jira_ops, "get_comments", lambda _key: {"ok": False})
    assert mod.check_rhoaieng_approval_status("RHOAIENG-5")["approved"] is False
    comments = {
        "ok": True,
        "comments": [
            {"body": {"text": "approved"}, "author": "dict"},
            {"body": "x" * 201 + " approved", "author": "long"},
        ],
    }
    monkeypatch.setattr(mod.jira_ops, "get_comments", lambda _key: comments)
    found = mod.check_rhoaieng_approval_status("RHOAIENG-6")
    assert found["approved"] is True and found["approval_comment"].startswith("[dict]")
    monkeypatch.setattr(mod.jira_ops, "get_comments", lambda _key: {"ok": True, "comments": [{"body": "none"}]})
    assert mod._search_approval_comments("RHOAIENG-7") is None
    monkeypatch.setattr(
        mod.jira_ops, "get_comments", lambda _key: {"ok": True, "comments": [{"body": "go ahead", "author": "a"}]}
    )
    assert "go ahead" in mod._search_approval_comments("RHOAIENG-8")


def test_rpa_and_release_date_delegates(monkeypatch):
    fake_validate = {"valid": True}
    monkeypatch.setitem(
        sys.modules,
        "validate_inputs",
        MagicMock(lookup_component_names=lambda img, versions, rpa: {versions[0]: [img, img]}),
    )
    assert mod.lookup_components_from_rpa(["a", "b"], ["v"], "dir") == {"v": ["a", "b"]}
    monkeypatch.setattr(mod._release_dates, "resolve_effective_until_dates", lambda versions: {v: {} for v in versions})
    monkeypatch.setattr(
        mod._release_dates,
        "validate_effective_until_date",
        lambda version, date: {**fake_validate, "version": version, "date": date},
    )
    assert mod.resolve_effective_until_dates(["v"]) == {"v": {}}
    assert mod.validate_effective_until_date("v", "date")["valid"] is True


def test_evaluate_decision_remaining_branches():
    base = {"checked": True, "permanent_exclusions": [], "existing_exceptions": []}
    assert mod.evaluate_decision(base, {}, "prod")["action"] == "create_new"
    base["existing_exceptions"] = [
        {"file": "x-prod.yaml", "has_componentNames": True, "componentNames": ["a"], "effectiveUntil": None}
    ]
    assert mod.evaluate_decision(base, {"v": ["a"]}, "prod")["action"] == "abort"
    base["existing_exceptions"] = [
        {"file": "x-prod.yaml", "has_componentNames": True, "componentNames": ["a", "b"], "effectiveUntil": "date"}
    ]
    assert mod.evaluate_decision(base, {"v": ["a"]}, "prod")["action"] == "extend"
    base["existing_exceptions"] = [
        {"file": "x-prod.yaml", "has_componentNames": False, "componentNames": [], "effectiveUntil": "date"}
    ]
    assert mod.evaluate_decision(base, {"v": ["a"]}, "prod")["action"] == "append_new_style"
    base["existing_exceptions"] = [
        {"file": "x-prod.yaml", "has_componentNames": True, "componentNames": ["b"], "effectiveUntil": "date"}
    ]
    assert mod.evaluate_decision(base, {"v": ["a"]}, "prod")["action"] == "create_new"
    base["permanent_exclusions"] = [{"file": "x-prod.yaml", "line": 4}]
    assert mod.evaluate_decision(base, {"v": ["a"]}, "prod")["action"] == "abort"
    base["permanent_exclusions"] = [{"file": "x-stage.yaml", "line": 4}]
    assert mod.evaluate_decision(base, {"v": ["a"]}, "prod")["action"] == "create_new"
    base["permanent_exclusions"] = []
    base["existing_exceptions"] = [
        {"file": "x-prod.yaml", "has_componentNames": True, "componentNames": ["b"], "effectiveUntil": None}
    ]
    assert mod.evaluate_decision(base, {"v": ["a"]}, "prod")["action"] == "create_new"


def test_fetch_group_members_pagination_and_failure(monkeypatch):
    responses = iter(
        [_Response({"values": [{"displayName": "A", "accountId": "1"}], "isLast": False}), _Response({"values": []})]
    )
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: next(responses))
    assert mod._fetch_group_members("team name", {}) == [{"displayName": "A", "accountId": "1"}]
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: _Response({"values": [{"displayName": "A", "accountId": "1"}], "isLast": True}),
    )
    assert mod._fetch_group_members("team", {}) == [{"displayName": "A", "accountId": "1"}]
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("down")))
    assert mod._fetch_group_members("team", {}) == []


def test_discover_user_groups_all_paths(monkeypatch):
    monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
    monkeypatch.delenv("JIRA_EMAIL", raising=False)
    assert mod.discover_user_groups()["source"] == "none"
    monkeypatch.setenv("JIRA_API_TOKEN", "token")
    monkeypatch.setenv("JIRA_EMAIL", "email")
    monkeypatch.setattr("getpass.getuser", lambda: "user")
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("myself")))
    assert "myself" in mod.discover_user_groups()["note"]
    monkeypatch.setattr("getpass.getuser", lambda: (_ for _ in ()).throw(RuntimeError("getuser")))
    assert mod.discover_user_groups()["user"] == "unknown"
    responses = iter([_Response({"accountId": "me", "displayName": "Me"}), _Response([])])
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: next(responses))
    assert mod.discover_user_groups()["groups_found"] == []
    responses = iter([_Response({"accountId": "me", "displayName": "Me"}), _Response([{"name": "g1"}])])
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: next(responses))
    monkeypatch.setattr(mod, "_fetch_group_members", lambda *_args: [])
    assert mod.discover_user_groups()["groups_found"] == []
    responses = iter([_Response({"accountId": "me", "displayName": "Me"}), OSError("groups")])

    def group_failure(*_args, **_kwargs):
        value = next(responses)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(urllib.request, "urlopen", group_failure)
    assert "user/groups" in mod.discover_user_groups()["note"]
    responses = iter([_Response({"accountId": "me", "displayName": "Me"}), _Response([{"name": "g1"}, {"name": ""}])])
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: next(responses))
    monkeypatch.setattr(mod, "_fetch_group_members", lambda *_args: [{"accountId": "me", "displayName": "Me"}])
    assert mod.discover_user_groups()["suggested_members"] == []
    responses = iter([_Response({"accountId": "me", "displayName": "Me"}), _Response([{"name": "g1"}, {"name": "g2"}])])
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: next(responses))
    monkeypatch.setattr(
        mod,
        "_fetch_group_members",
        lambda name, _headers: (
            [{"accountId": "2", "displayName": "Z"}, {"accountId": "2", "displayName": "Z"}]
            if name == "g1"
            else [{"accountId": "3", "displayName": "A"}]
        ),
    )
    result = mod.discover_user_groups()
    assert result["groups_found"] == ["g1", "g2"]
    assert [m["accountId"] for m in result["suggested_members"]] == ["3", "2"]


def test_run_preflight_early_error_and_full_paths(monkeypatch):
    monkeypatch.setattr(mod, "fetch_rhoaieng_ticket", lambda _url: {"error": "bad"})
    assert "Cannot fetch" in mod.run_preflight("url", [], "prod")["user_confirmation_required"][0]
    monkeypatch.setattr(
        mod,
        "fetch_rhoaieng_ticket",
        lambda _url: {"key": "R-1", "type": "Bug", "priority": "Blocker", "detected_rule": "family:rule"},
    )
    monkeypatch.setattr(mod, "check_rhoaieng_approval_status", lambda _url: {"approved": False, "reason": "pending"})
    monkeypatch.setattr(mod, "lookup_components_from_rpa", lambda *_args: {"v": ["c"]})
    monkeypatch.setattr(mod, "resolve_effective_until_dates", lambda _versions: {"v": {"effectiveUntil": None}})
    monkeypatch.setattr(mod, "search_related_psx", lambda _rule: [{"key": "P-1"}])
    monkeypatch.setattr(
        mod.conforma_policy_ops,
        "search_existing_exceptions",
        lambda *_args: {"checked": True, "permanent_exclusions": [], "existing_exceptions": []},
    )
    monkeypatch.setattr(
        mod,
        "discover_user_groups",
        lambda: {
            "suggested_members": [{"displayName": str(i)} for i in range(6)],
            "groups_found": ["g"],
            "source": "jira_groups",
        },
    )
    monkeypatch.setattr(mod, "check_duplicate_psx_tickets", lambda *_args: [{"key": "P-2"}])
    result = mod.run_preflight("url", ["x"], "prod", versions_override=["v"], image_bases=["img"])
    assert result["duplicate_check"]["count"] == 1
    assert any("(+1 more)" in item for item in result["user_confirmation_required"])
    monkeypatch.setattr(mod, "evaluate_decision", lambda *_args, **_kwargs: {"proceed": False, "reason": "blocked"})
    blocked = mod.run_preflight("url", [], "prod", rule_override="rule", versions_override=[])
    assert blocked["decision"]["proceed"] is False


def test_run_preflight_no_optional_inputs_and_no_rule(monkeypatch):
    monkeypatch.setattr(mod, "fetch_rhoaieng_ticket", lambda _url: {"key": "R-1", "type": "Bug", "priority": "Blocker"})
    monkeypatch.setattr(mod, "check_rhoaieng_approval_status", lambda _url: {"approved": True, "reason": "ok"})
    monkeypatch.setattr(mod, "discover_user_groups", lambda: {"suggested_members": []})
    monkeypatch.setattr(mod, "search_related_psx", lambda _rule: [])
    monkeypatch.setattr(
        mod.conforma_policy_ops,
        "search_existing_exceptions",
        lambda *_args: {"checked": True, "permanent_exclusions": [], "existing_exceptions": []},
    )
    result = mod.run_preflight("url", [], "prod")
    assert result["rule"]["source"] == "not_found"
    assert result["related_psx"] == {"found": [], "count": 0}
    result = mod.run_preflight("url", [], "prod", rule_override="rule", image_bases=["img"])
    assert result["duplicate_check"] == {}


def test_run_preflight_all_dates_type_warning_and_no_duplicates(monkeypatch):
    monkeypatch.setattr(mod, "fetch_rhoaieng_ticket", lambda _url: {"key": "R-1", "type_warning": "warning"})
    monkeypatch.setattr(mod, "check_rhoaieng_approval_status", lambda _url: {"approved": True, "reason": "ok"})
    monkeypatch.setattr(mod, "resolve_effective_until_dates", lambda _versions: {"v": {"effectiveUntil": "date"}})
    monkeypatch.setattr(mod, "search_related_psx", lambda _rule: [])
    monkeypatch.setattr(
        mod.conforma_policy_ops,
        "search_existing_exceptions",
        lambda *_args: {"checked": True, "permanent_exclusions": [], "existing_exceptions": []},
    )
    monkeypatch.setattr(mod, "discover_user_groups", lambda: {"suggested_members": []})
    monkeypatch.setattr(mod, "check_duplicate_psx_tickets", lambda *_args: [])
    result = mod.run_preflight("url", [], "prod", rule_override="rule", versions_override=["v"])
    assert result["duplicate_check"]["count"] == 0
    assert "warning" in result["user_confirmation_required"]


def test_run_preflight_reports_release_data_error_without_unknown_date_fallback(monkeypatch):
    monkeypatch.setattr(mod, "fetch_rhoaieng_ticket", lambda _url: {"key": "R-1"})
    monkeypatch.setattr(mod, "check_rhoaieng_approval_status", lambda _url: {"approved": True, "reason": "ok"})

    def fail_date_lookup(_versions):
        raise mod._release_dates.ReleaseDataError("release data is unavailable")

    monkeypatch.setattr(mod, "resolve_effective_until_dates", fail_date_lookup)

    result = mod.run_preflight("url", [], "prod", versions_override=["rhoai-3.6"])

    assert result["error"] == "release data is unavailable"
    assert result["status"] == "error"
    assert result["effective_until"] == {}
    assert not any("No default EOS dates" in item for item in result["user_confirmation_required"])


def test_parse_args_and_main(monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "argv", ["x", "--check-existing-exception", "--rule", "r", "--components", "a,b", "--policy-files", "p"]
    )
    args = mod.parse_args()
    assert args.components == "a,b"
    monkeypatch.setattr(
        mod.conforma_policy_ops, "check_existing_exception_gate", lambda **_kwargs: {"status": "blocked"}
    )
    assert mod.main() == 1
    assert json.loads(capsys.readouterr().out)["status"] == "blocked"
    monkeypatch.setattr(
        sys, "argv", ["x", "--rhoaieng-url", "R-1", "--policy-files", "p", "--versions", "v", "--image-bases", "i"]
    )
    monkeypatch.setattr(mod, "run_preflight", lambda **_kwargs: {"ok": True})
    assert mod.main() == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True}
    monkeypatch.setattr(mod, "run_preflight", lambda **_kwargs: {"status": "error", "error": "bad release data"})
    assert mod.main() == 1
    assert json.loads(capsys.readouterr().out) == {"status": "error", "error": "bad release data"}


@pytest.mark.parametrize(
    "argv",
    [
        ["x", "--policy-files", "p"],
        ["x", "--check-existing-exception", "--policy-files", "p", "--components", "a"],
        ["x", "--check-existing-exception", "--policy-files", "p", "--rule", "r"],
    ],
)
def test_parse_args_validation(argv, monkeypatch):
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit):
        mod.parse_args()


def test_script_entrypoint_is_mocked_and_exits_zero(monkeypatch):
    monkeypatch.setattr(mod.conforma_policy_ops, "check_existing_exception_gate", lambda **_kwargs: {"status": "ok"})
    monkeypatch.setattr(
        sys,
        "argv",
        ["preflight_check.py", "--check-existing-exception", "--rule", "r", "--components", "c", "--policy-files", "p"],
    )
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_path(
            str(mod.Path(__file__).parents[2] / "skills/conforma-exception/scripts/preflight_check.py"),
            run_name="__main__",
        )
    assert exc_info.value.code == 0


class TestEvaluateDecision:
    def test_abort_when_existing_exception_check_is_unavailable(self):
        result = mod.evaluate_decision(
            existing_exceptions={"checked": False, "reason": "No local clone"},
            components_per_version={"rhoai-3.4": ["odh-dashboard-v3-4"]},
            environment="prod",
        )
        assert result["proceed"] is False
        assert result["action"] == "abort"
        assert "Refusing to create" in result["reason"]
        assert result["details"]["failure"] == "exception_discovery_unavailable"

    def test_abort_on_permanent_global_exclusion_in_target_env(self):
        result = mod.evaluate_decision(
            existing_exceptions={
                "checked": True,
                "permanent_exclusions": [
                    {
                        "file": "config/.../registry-rhoai-prod.yaml",
                        "line": 10,
                        "type": "permanent_global_exclusion",
                    }
                ],
                "existing_exceptions": [],
            },
            components_per_version={"rhoai-3.4": ["odh-dashboard-v3-4"]},
            environment="prod",
        )
        assert result["proceed"] is False
        assert result["action"] == "abort"
        assert "permanently excluded" in result["reason"]

    def test_abort_on_permanent_scoped_exception(self):
        result = mod.evaluate_decision(
            existing_exceptions={
                "checked": True,
                "permanent_exclusions": [],
                "existing_exceptions": [
                    {
                        "file": "registry-rhoai-prod.yaml",
                        "has_componentNames": True,
                        "componentNames": ["odh-dashboard-v3-4", "odh-model-v3-4"],
                        "effectiveUntil": None,
                    }
                ],
            },
            components_per_version={"rhoai-3.4": ["odh-dashboard-v3-4"]},
            environment="prod",
        )
        assert result["proceed"] is False
        assert result["action"] == "abort"

    def test_extend_when_matching_component_names_and_effective_until(self):
        result = mod.evaluate_decision(
            existing_exceptions={
                "checked": True,
                "permanent_exclusions": [],
                "existing_exceptions": [
                    {
                        "file": "registry-rhoai-prod.yaml",
                        "has_componentNames": True,
                        "componentNames": ["odh-dashboard-v3-4"],
                        "effectiveUntil": "2026-12-01T00:00:00Z",
                    }
                ],
            },
            components_per_version={"rhoai-3.4": ["odh-dashboard-v3-4"]},
            environment="prod",
        )
        assert result["proceed"] is True
        assert result["action"] == "extend"

    def test_append_new_style_when_old_style_exists(self):
        result = mod.evaluate_decision(
            existing_exceptions={
                "checked": True,
                "permanent_exclusions": [],
                "existing_exceptions": [
                    {
                        "file": "registry-rhoai-prod.yaml",
                        "has_componentNames": False,
                        "componentNames": [],
                        "effectiveUntil": "2026-12-01T00:00:00Z",
                    }
                ],
            },
            components_per_version={"rhoai-3.4": ["odh-dashboard-v3-4"]},
            environment="prod",
        )
        assert result["proceed"] is True
        assert result["action"] == "append_new_style"

    def test_create_new_when_different_component_names(self):
        result = mod.evaluate_decision(
            existing_exceptions={
                "checked": True,
                "permanent_exclusions": [],
                "existing_exceptions": [
                    {
                        "file": "registry-rhoai-prod.yaml",
                        "has_componentNames": True,
                        "componentNames": ["odh-other-v3-4"],
                        "effectiveUntil": "2026-12-01T00:00:00Z",
                    }
                ],
            },
            components_per_version={"rhoai-3.4": ["odh-dashboard-v3-4"]},
            environment="prod",
        )
        assert result["proceed"] is True
        assert result["action"] == "create_new"

    def test_stage_permanent_exclusion_does_not_block_prod(self):
        result = mod.evaluate_decision(
            existing_exceptions={
                "checked": True,
                "permanent_exclusions": [
                    {
                        "file": "config/.../registry-rhoai-stage.yaml",
                        "line": 5,
                    }
                ],
                "existing_exceptions": [],
            },
            components_per_version={"rhoai-3.4": ["odh-dashboard-v3-4"]},
            environment="prod",
        )
        assert result["proceed"] is True
        assert result["action"] == "create_new"
