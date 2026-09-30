from __future__ import annotations

import json
import time
import urllib.error

import jira_description_builders as builders


def test_jira_builder_auth_and_basic_descriptions(monkeypatch):
    monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "token")
    email, auth = builders._jira_auth()
    assert email == "user@example.com" and auth
    assert builders.build_exception_label("rule", ["component"]) == "Exception - rule:component"
    assert builders.build_exception_label("rule", []) == "Exception - rule:unknown"
    assert (
        "Rule: rule"
        in builders.build_rhoaieng_description("rule", ["component"], "3.5", "2026-10-01", None)["content"][0][
            "content"
        ][0]["text"]
    )


def test_jira_auth_returns_none_when_either_credential_is_missing(monkeypatch):
    assert builders._ensure_jira_env() is None
    monkeypatch.delenv("JIRA_EMAIL", raising=False)
    monkeypatch.setenv("JIRA_API_TOKEN", "token")
    assert builders._jira_auth() is None
    monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
    monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
    assert builders._jira_auth() is None


class _Response:
    def __init__(self, status=200, body=b"{}", read_error=None):
        self.status = status
        self._body = body
        self._read_error = read_error

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        if self._read_error:
            raise self._read_error
        return self._body

    def close(self):
        return None


def test_jira_rest_put_handles_auth_success_http_and_generic_errors(monkeypatch):
    monkeypatch.delenv("JIRA_EMAIL", raising=False)
    monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
    assert builders._jira_rest_put("issue/ABC-1", {"x": 1}) == {
        "ok": False,
        "status": 0,
        "error": "JIRA_API_TOKEN/EMAIL not configured",
    }

    monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "token")
    requests = []

    def request(url, **kwargs):
        requests.append((url, kwargs))
        return object()

    monkeypatch.setattr("urllib.request.Request", request)
    responses = iter([_Response(204), _Response(201)])
    monkeypatch.setattr("urllib.request.urlopen", lambda *_args, **_kwargs: next(responses))
    assert builders._jira_rest_put("issue/ABC-1", {"x": 1})["ok"] is True
    assert builders._jira_rest_put("issue/ABC-1", {"x": 1})["ok"] is False
    assert requests[0][0].endswith("/issue/ABC-1")
    assert json.loads(requests[0][1]["data"]) == {"x": 1}

    error = urllib.error.HTTPError("url", 403, "forbidden", {}, _Response(body=b"denied"))
    monkeypatch.setattr("urllib.request.urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(error))
    result = builders._jira_rest_put("issue/ABC-1", {})
    assert result == {"ok": False, "status": 403, "error": "denied"}

    error = urllib.error.HTTPError("url", 500, "failed", {}, _Response(read_error=ValueError("bad body")))
    monkeypatch.setattr("urllib.request.urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(error))
    assert builders._jira_rest_put("issue/ABC-1", {})["error"] == ""
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("offline"))
    )
    assert builders._jira_rest_put("issue/ABC-1", {})["error"] == "offline"


def test_description_builders_cover_optional_and_default_sections(monkeypatch):
    monkeypatch.setattr(builders, "build_provenance_footer", lambda: "PROVENANCE")
    approval = builders.build_rhoaieng_description(
        "rule", ["a", "b"], "3.5", "2026-10-01", "psx", "scope", "risk", "fix"
    )
    approval_text = approval["content"][0]["content"][0]["text"]
    assert all(
        value in approval_text
        for value in ("Scope: scope", "Risk: risk", "Remediation: fix", "PSX/OCPEXCEPT Ticket: psx", "PROVENANCE")
    )
    remediation = builders.build_rhoaieng_remediation_description("rule", ["a"], "3.5", "until", None)
    assert "Approval Ticket" not in remediation["content"][0]["content"][0]["text"]
    report = builders.build_rhoaieng_violation_report_description("rule", ["a"], "3.5", "until")
    assert "Fix Target Version" not in report["content"][0]["content"][0]["text"]
    filled = builders.build_psx_filled_adf("rule", ["a", "b"], "3.5", "until", "rhoaieng")
    filled_text = json.dumps(filled)
    assert "Affected RHOAI container components: a, b" in filled_text
    custom = builders.build_psx_filled_adf("rule", ["a"], "3.5", "until", "url", "scope", "risk", "fix", "impact")
    custom_text = json.dumps(custom)
    assert all(value in custom_text for value in ("scope", "risk", "fix", "impact"))


def test_authorized_party_field_uses_jira_search_and_put(monkeypatch):
    monkeypatch.setattr(builders, "_ensure_jira_env", lambda: None)
    monkeypatch.setattr(
        builders.jira_ops, "search_user", lambda _: {"found": True, "account_id": "acct", "display_name": "User"}
    )
    monkeypatch.setattr(builders, "_jira_rest_put", lambda path, payload: {"ok": True, "error": ""})
    assert builders._set_authorized_party_field("ABC-1", "User") == {
        "ok": True,
        "action": "set_authorized_party",
        "ticket_key": "ABC-1",
        "user_matched": "User",
        "account_id": "acct",
        "error": "",
    }


def test_authorized_party_field_fallback_search_paths(monkeypatch):
    monkeypatch.setattr(builders, "_ensure_jira_env", lambda: None)
    monkeypatch.setattr(builders.jira_ops, "search_user", lambda _: {"found": False})
    monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "token")
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda *_args, **_kwargs: _Response(
            body=json.dumps(
                [
                    {"displayName": "Other", "accountId": "other"},
                    {"displayName": "Target User", "accountId": "target"},
                ]
            ).encode()
        ),
    )
    monkeypatch.setattr(builders, "_jira_rest_put", lambda *_args: {"ok": False, "error": "put failed"})
    result = builders._set_authorized_party_field("ABC-1", "target user")
    assert result["account_id"] == "target" and result["ok"] is False

    monkeypatch.setattr("urllib.request.urlopen", lambda *_args, **_kwargs: _Response(body=b"[]"))
    result = builders._set_authorized_party_field("ABC-1", "Missing")
    assert result["error"] == "user 'Missing' not found (0 results)"
    monkeypatch.delenv("JIRA_EMAIL", raising=False)
    assert builders._set_authorized_party_field("ABC-1", "Missing")["error"] == "JIRA auth not configured"

    monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "token")
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("search down"))
    )
    assert "user search failed: search down" in builders._set_authorized_party_field("ABC-1", "User")["error"]
    monkeypatch.setattr(builders.jira_ops, "search_user", lambda _: (_ for _ in ()).throw(RuntimeError("jira down")))
    monkeypatch.delenv("JIRA_EMAIL", raising=False)
    assert builders._set_authorized_party_field("ABC-1", "User")["error"] == "JIRA auth not configured"


def test_fill_template_and_summary_variants(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    calls = []

    def put(path, payload):
        calls.append((path, payload))
        return {"ok": True, "status": 204, "error": ""}

    monkeypatch.setattr(builders, "_jira_rest_put", put)
    monkeypatch.setattr(builders, "_set_authorized_party_field", lambda *_args: {"ok": True})
    result = builders.fill_psx_template("ABC-1", "rule", ["a"], "3.5", "until", "url")
    assert result["authorized_party_set"] is False and result["description_status"] == 204
    result = builders.fill_psx_template("ABC-1", "rule", ["a"], "3.5", "until", "url", authorized_party="User")
    assert result["authorized_party_set"] is True
    assert len(calls) == 2
    assert builders.build_summary(
        "PSX", "rule", ["a", "b", "c", "d"], "3.5", "context", "vendor", "violation_report"
    ).startswith("[vendor] [Conforma Violation]")
    assert builders.build_summary("PSX", "rule", ["a"], "3.5", None, None, "remediation").startswith("[Code Fix]")
    assert (
        builders.build_summary("PSX", "rule", [], "3.5", None, None, "unknown") == "[Exception Approval] rule -  - 3.5"
    )


def test_jira_builder_optional_sections_and_summary():
    description = builders.build_rhoaieng_remediation_description(
        "rule", ["component"], "3.5", "2026-10-01", "https://approval", "scope", "remediation"
    )
    assert "Approval Ticket" in description["content"][0]["content"][0]["text"]
    report = builders.build_rhoaieng_violation_report_description(
        "rule", ["component"], "3.5", "2026-10-01", "3.6", "scope"
    )
    assert "Fix Target Version" in report["content"][0]["content"][0]["text"]
    assert (
        "Conforma Exception Request"
        in builders.build_psx_description("rule", ["component"], "3.5", "2026-10-01", "approval")["content"][0][
            "content"
        ][0]["text"]
    )
