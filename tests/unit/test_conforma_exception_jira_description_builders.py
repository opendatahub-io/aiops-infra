from __future__ import annotations

import jira_description_builders as builders


def test_jira_builder_auth_and_basic_descriptions(monkeypatch):
    monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "token")
    email, auth = builders._jira_auth()
    assert email == "user@example.com" and auth
    assert builders.build_exception_label("rule", ["component"]) == "Exception - rule:component"
    assert builders.build_exception_label("rule", []) == "Exception - rule:unknown"
    assert "Rule: rule" in builders.build_rhoaieng_description("rule", ["component"], "3.5", "2026-10-01", None)["content"][0]["content"][0]["text"]


def test_jira_builder_optional_sections_and_summary():
    description = builders.build_rhoaieng_remediation_description(
        "rule", ["component"], "3.5", "2026-10-01", "https://approval", "scope", "remediation"
    )
    assert "Approval Ticket" in description["content"][0]["content"][0]["text"]
    report = builders.build_rhoaieng_violation_report_description("rule", ["component"], "3.5", "2026-10-01", "3.6", "scope")
    assert "Fix Target Version" in report["content"][0]["content"][0]["text"]
    assert "Conforma Exception Request" in builders.build_psx_description("rule", ["component"], "3.5", "2026-10-01", "approval")["content"][0]["content"][0]["text"]
