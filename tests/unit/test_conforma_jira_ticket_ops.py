"""Tests for scripts/conforma_jira_ticket_ops.py (dual-mode: CLI + importable).

All Jira and catalog I/O is mocked -- no live calls.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

import conforma_jira_ticket_ops as mod
import pytest
import yaml

JIRA_BASE = "https://redhat.atlassian.net"


@pytest.fixture(autouse=True)
def successful_refinement_transition(monkeypatch):
    monkeypatch.setattr(mod.jira_ops, "transition_issue", lambda key, name: {"ok": True})


@pytest.fixture(autouse=True)
def successful_write_authorization(monkeypatch):
    monkeypatch.setattr(
        mod.conforma_context_ops,
        "resolve_write_authorization",
        lambda run_dir, action, preview_fingerprint: {
            "authorized": True,
            "source": "unattended_policy",
            "reason": "unattended_policy_matches_preview",
        },
    )


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------
CATALOG = [
    {
        "konflux_components": ["odh-ogx-core"],
        "jira_components": [{"name": "AI-Guardrails"}],
        "team": "AI-Guardrails",
    },
    {
        "konflux_components": ["odh-vllm"],
        "jira_components": ["AI Serving"],
        "org": "Serving",
    },
]

OPEN_TICKET = {
    "key": "RHOAIENG-80001",
    "summary": "Conforma violation: rpm_signature.allowed:1234567890abcdef in odh-ogx-core-v3-6",
    "description": (
        "Conforma violation: rpm_signature.allowed:1234567890abcdef\n"
        "Release: rhoai-3.6\n"
        "Environment: prod\n"
        "Konflux components: odh-ogx-core-v3-6"
    ),
    "status": "In Progress",
    "labels": [
        "conforma",
        "conforma-violation",
        "conforma-rhoai-3-6-odh-ogx-core-rpm-signature-allowed-1234567890abcdef",
    ],
    "components": ["AI-Guardrails"],
    "priority": "Blocker",
    "assignee": "Bob",
    "target_versions": ["RHOAI 3.6"],
    "url": f"{JIRA_BASE}/browse/RHOAIENG-80001",
}

CLOSED_TICKET = {
    "key": "RHOAIENG-70681",
    "summary": "Conforma violation: rpm_signature.allowed:1234567890abcdef in odh-ogx-core-v3-6",
    "description": (
        "Conforma violation: rpm_signature.allowed:1234567890abcdef\n"
        "Release: rhoai-3.6\n"
        "Environment: prod\n"
        "Konflux components: odh-ogx-core-v3-6"
    ),
    "status": "Closed",
    "labels": [
        "conforma",
        "conforma-violation",
        "conforma-rhoai-3-6-odh-ogx-core-rpm-signature-allowed-1234567890abcdef",
    ],
    "components": ["AI-Guardrails"],
    "priority": "Blocker",
    "assignee": None,
    "target_versions": ["RHOAI 3.6"],
    "url": f"{JIRA_BASE}/browse/RHOAIENG-70681",
}


def _violation(**overrides):
    violation = {
        "rule": "rpm_signature.allowed:1234567890abcdef",
        "coverage": "not_covered",
        "uncovered_components": ["odh-ogx-core-v3-6"],
        "all_components": ["odh-ogx-core-v3-6"],
        "jira_components": ["AI-Guardrails"],
        "detail": "RPM not signed with allowed key",
    }
    violation.update(overrides)
    return violation


def _search_result(*tickets):
    return {"issues": [dict(t) for t in tickets], "total": len(tickets)}


def test_discovery_rejects_projects_without_a_field_mapping(monkeypatch):
    with pytest.raises(ValueError, match="No Jira field mapping"):
        mod.discover_conforma_tickets(projects=["UNKNOWN"])


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
class TestIsOpen:
    def test_unknown_or_empty_status_is_open(self):
        assert mod.is_open(None) is True
        assert mod.is_open("") is True
        assert mod.is_open("In Progress") is True

    def test_closed_statuses(self):
        for status in ("Done", "Closed", "CANCELED", " cancelled "):
            assert mod.is_open(status) is False, status


class TestBuildTicketSummary:
    def test_joins_components(self):
        assert (
            mod.build_ticket_summary("hermetic_task.hermetic", ["a", "b"])
            == "Conforma violation: hermetic_task.hermetic in a, b"
        )

    def test_includes_shared_semantic_details(self):
        title = mod.build_ticket_summary("rpm_signature.allowed", ["component"], ["openssl-1.1"])
        assert title == "Conforma violation: rpm_signature.allowed (openssl-1.1) in component"
        assert "[conforma]" not in title
        assert "(openssl-1.1)" in title

    def test_compacts_long_component_summary_under_jira_limit(self):
        components = [f"component-{index}-with-a-long-name-v3-6" for index in range(10)]
        summary = mod.build_ticket_summary(
            "sbom_spdx.allowed_package_sources", components, ["https://example.com/" * 20]
        )
        assert len(summary) <= mod.MAX_JIRA_SUMMARY_LENGTH
        assert summary.startswith("Conforma violation: sbom_spdx.allowed_package_sources in component-0")
        assert "+9 components" in summary

    def test_raises_when_rule_cannot_fit_summary_limit(self):
        with pytest.raises(mod.JiraSummaryError, match="cannot fit"):
            mod.build_ticket_summary("r" * mod.MAX_JIRA_SUMMARY_LENGTH, ["component"])

    def test_compacts_an_individually_long_component(self):
        summary = mod.build_ticket_summary("rule", ["x" * 500])
        assert len(summary) <= mod.MAX_JIRA_SUMMARY_LENGTH
        assert summary.endswith("…")

    def test_summary_boundaries_are_deterministic(self):
        prefix = "Conforma violation: rule in "
        for target_length in (254, 255):
            component = "x" * (target_length - len(prefix))
            summary = mod.build_ticket_summary("rule", [component])
            assert len(summary) == target_length
        over_limit = "x" * (256 - len(prefix))
        compacted = mod.build_ticket_summary("rule", [over_limit])
        assert len(compacted) <= mod.MAX_JIRA_SUMMARY_LENGTH

    def test_long_semantic_title_keeps_a_deterministic_omission_marker(self):
        details = [f"detail-{index}-" + "x" * 80 for index in range(8)]
        metadata = mod.build_ticket_summary_metadata("rule", ["component"], details)
        assert metadata["compacted"] is True
        assert metadata["summary"].startswith("Conforma violation: rule (")
        assert "+" in metadata["summary"]
        assert metadata["omitted_semantic_details"] > 0

    def test_compacted_proposal_description_preserves_all_details(self, monkeypatch):
        components = [f"component-{index}-v3-6" for index in range(10)]
        details = ["https://example.com/package-a", "https://example.com/package-b"]
        prepared = {"rule": "sbom_spdx.allowed_package_sources"}
        group = {
            "group_id": "group",
            "jira_component": "DevOps",
            "team": None,
            "konflux_components": components,
            "prior_issues": [],
            "unique_labels": ["label"],
        }
        violation = {
            "semantic_details": details,
            "descriptions": ["description"],
            "messages": ["message"],
            "solution": "solution",
        }
        monkeypatch.setattr(mod.conforma_jira_ops, "normalize_conforma_components", lambda *_: ["DevOps"])
        result = mod._prepare_creation_group(prepared, group, violation, "rhoai-3.6", "prod", "3.6 GA")
        assert result["creation"]["summary_compacted"] is True
        assert all(component in result["creation"]["description"] for component in components)
        assert all(detail in result["creation"]["description"] for detail in details)
        checklist_table = next(
            node for node in result["creation"]["description_adf"]["content"] if node.get("type") == "table"
        )
        assert [mod.jira_checklist_ops._row_component(row) for row in checklist_table["content"][1:]] == sorted(
            components
        )

    def test_summary_metadata_is_stable_and_records_compaction(self):
        metadata = mod.build_ticket_summary_metadata("rule", ["a", "b"])
        assert metadata == {"summary": "Conforma violation: rule in a, b", "compacted": False, "original_length": 32}
        long_metadata = mod.build_ticket_summary_metadata("rule", ["x" * 500])
        assert long_metadata["compacted"] is True
        assert long_metadata["original_length"] > mod.MAX_JIRA_SUMMARY_LENGTH


class TestRelatedLinkType:
    def test_selects_preferred_supported_name_case_insensitively(self):
        assert mod.select_related_link_type(["Blocks", "relates to"]) == "relates to"

    def test_returns_none_without_supported_name(self):
        assert mod.select_related_link_type(["Blocks", "Duplicates"]) is None

    def test_discovery_failure_is_structured_warning(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "get_issue_link_types", lambda: (_ for _ in ()).throw(RuntimeError("down")))
        selected, warning = mod.resolve_related_link_type()
        assert selected is None
        assert "Could not discover" in warning

    def test_discovery_without_supported_type_is_structured_warning(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "get_issue_link_types", lambda: ["Blocks"])
        selected, warning = mod.resolve_related_link_type()
        assert selected is None
        assert "No supported" in warning

    def test_discovery_selects_supported_type(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "get_issue_link_types", lambda: ["Blocks", "Relates to"])
        assert mod.resolve_related_link_type() == ("Relates to", None)

    def test_strict_rule_match_rejects_empty_rule(self):
        assert mod.strict_rule_matches({"summary": "anything"}, "") is False


class TestStripVersionSuffix:
    def test_strips_suffix(self):
        assert mod.strip_version_suffix("odh-ogx-core-v3-5-ea-1") == "odh-ogx-core"

    def test_no_suffix(self):
        assert mod.strip_version_suffix("odh-ogx-core") == "odh-ogx-core"


class TestComponentsOverlap:
    def test_ticket_stem_in_konflux_component(self):
        assert mod.components_overlap(OPEN_TICKET, ["odh-ogx-core-v3-6"], []) is True

    def test_konflux_stem_in_summary(self):
        ticket = {
            "summary": "Conforma issue for odh-vllm",
            "description": None,
            "components": [],
        }
        assert mod.components_overlap(ticket, ["odh-vllm-v3-6"], []) is True

    def test_jira_component_match(self):
        ticket = {
            "summary": "some unrelated text",
            "description": None,
            "components": ["AI-Guardrails"],
        }
        assert mod.components_overlap(ticket, ["zzz-unknown"], ["ai-guardrails"]) is True

    def test_no_overlap(self):
        ticket = {
            "summary": "unrelated",
            "description": None,
            "components": ["Other"],
        }
        assert mod.components_overlap(ticket, ["zzz-unknown"], ["Unrelated"]) is False

    def test_empty_stem_ignored(self):
        ticket = {"summary": "Conforma violation: r - -v3-6 - rhoai-3.6", "description": "", "components": []}
        # Keep the defensive empty-stem branch covered even if the summary
        # parser tightens its accepted component syntax in the future.
        original = mod.conforma_jira_ops._extract_component_stems
        mod.conforma_jira_ops._extract_component_stems = lambda *args: [""]
        try:
            assert mod.components_overlap(ticket, ["odh-ogx-core"], []) is False
        finally:
            mod.conforma_jira_ops._extract_component_stems = original
        assert mod.components_overlap(ticket, ["", " "], ["None"]) is False


class TestRuleMatches:
    def test_exact_rule_in_summary(self):
        assert mod.rule_matches(OPEN_TICKET, "rpm_signature.allowed:1234567890abcdef") is True

    def test_rule_from_description_text(self):
        ticket = {
            "summary": "RPM issue",
            "description": "key 1234567890abcdef used",
        }
        assert mod.rule_matches(ticket, "rpm_signature.allowed:1234567890abcdef") is True

    def test_no_match(self):
        ticket = {"summary": "completely unrelated", "description": ""}
        assert mod.rule_matches(ticket, "hermetic_task.hermetic") is False

    def test_tfa_failed_test_text_is_not_strict_conforma_rule_evidence(self):
        ticket = {
            "key": "RHOAIENG-99067",
            "summary": "[testops] Failed test: test_cluster_node_healthy",
            "description": (
                "TFA Sign-Off workflow failed for RHOAI 3.6.0-ea.2. The test test_cluster_node_healthy failed."
            ),
            "comments": [],
            "history": [],
        }
        assert mod.rule_matches(ticket, "test.no_failed_tests") is True
        assert mod.strict_rule_matches(ticket, "test.no_failed_tests") is False


class TestMatchViolationToTickets:
    def test_open_match_and_closed_prior(self):
        tickets = [OPEN_TICKET, CLOSED_TICKET]
        result = mod.match_violation_to_tickets(_violation(), tickets)
        assert result["existing"]["key"] == "RHOAIENG-80001"
        assert [p["key"] for p in result["prior_issues"]] == ["RHOAIENG-70681"]

    def test_multiple_open_matches_keep_the_first_existing_ticket(self):
        second_open_ticket = {**OPEN_TICKET, "key": "RHOAIENG-80002"}
        result = mod.match_violation_to_tickets(_violation(), [OPEN_TICKET, second_open_ticket])
        assert result["existing"]["key"] == OPEN_TICKET["key"]

    def test_no_match(self):
        tickets = [{"summary": "unrelated", "description": None, "status": "Open"}]
        result = mod.match_violation_to_tickets(_violation(), tickets)
        assert result == {"existing": None, "prior_issues": []}


def test_prepare_groups_uses_component_specific_semantic_details(monkeypatch):
    mapping = {"odh-ogx-core-v3-6": "AI-Guardrails", "odh-vllm-v3-6": "AI Serving"}
    monkeypatch.setattr(mod.component_catalog_ops, "resolve_jira_components", lambda names, catalog: mapping)
    violation = _two_group_violation(rule="rule.semantic")
    lookup = {
        ("rule.semantic", "odh-ogx-core-v3-6"): ["key-a", "key-a"],
        ("rule.semantic", "odh-vllm-v3-6"): ["key-b"],
    }
    result = mod.prepare_violation_groups(violation, [], CATALOG, "rhoai-3.6", lookup)
    assert [group["semantic_details"] for group in result["groups"]] == [["key-a"], ["key-b"]]
    without_lookup = mod.prepare_violation_groups(violation, [], CATALOG, "rhoai-3.6")
    assert without_lookup["groups"]


def test_load_semantic_detail_lookup_rejects_missing_or_out_of_run_source(monkeypatch, tmp_path):
    monkeypatch.setattr(mod.conforma_context_ops, "load", lambda _run_dir: {"steps": {"parse": {}}})
    with pytest.raises(RuntimeError, match="violations_yaml is missing"):
        mod._load_semantic_detail_lookup(tmp_path)
    outside = tmp_path.parent / "outside-violations.yaml"
    outside.write_text("violation_data: {}", encoding="utf-8")
    monkeypatch.setattr(
        mod.conforma_context_ops,
        "load",
        lambda _run_dir: {"steps": {"parse": {"violations_yaml": str(outside)}}},
    )
    with pytest.raises(RuntimeError, match="beneath"):
        mod._load_semantic_detail_lookup(tmp_path)

    source = tmp_path / "violations.yaml"
    monkeypatch.setattr(
        mod.conforma_context_ops,
        "load",
        lambda _run_dir: {"steps": {"parse": {"violations_yaml": "violations.yaml"}}},
    )
    source.write_text("[not, a, mapping]", encoding="utf-8")
    with pytest.raises(RuntimeError, match="violation_data"):
        mod._load_semantic_detail_lookup(tmp_path)
    source.write_text("violation_data: []", encoding="utf-8")
    with pytest.raises(RuntimeError, match="violation_data"):
        mod._load_semantic_detail_lookup(tmp_path)
    source.write_text("violation_data:\n  violations_by_rule: []\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="violations_by_rule"):
        mod._load_semantic_detail_lookup(tmp_path)
    source.write_text("not: [valid", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Could not load"):
        mod._load_semantic_detail_lookup(tmp_path)


def test_plan_semantic_title_repairs_is_label_driven_open_only(monkeypatch):
    violation = _violation(rule="rpm_signature.allowed", semantic_details=["05b555b38483c65d"])
    ticket = {
        **OPEN_TICKET,
        "summary": "Conforma violation: rpm_signature.allowed in odh-ogx-core-v3-6",
        "labels": [mod.build_violation_label("rhoai-3.6", "odh-ogx-core-v3-6", "rpm_signature.allowed")],
    }
    closed = {**ticket, "key": "RHOAIENG-80002", "status": "Closed"}
    result = mod.plan_semantic_title_repairs(
        [violation],
        [ticket, closed],
        CATALOG,
        "rhoai-3.6",
        {("rpm_signature.allowed", "odh-ogx-core-v3-6"): ["05b555b38483c65d"]},
    )
    assert result["repairs"][0]["desired_summary"] == (
        "Conforma violation: rpm_signature.allowed (05b555b38483c65d) in odh-ogx-core-v3-6"
    )
    assert any(item["key"] == "RHOAIENG-80002" and item["reason"] == "closed_ticket" for item in result["skipped"])
    already = {**ticket, "summary": "rpm_signature.allowed (05b555b38483c65d) in component"}
    already_result = mod.plan_semantic_title_repairs(
        [violation],
        [already],
        CATALOG,
        "rhoai-3.6",
        {("rpm_signature.allowed", "odh-ogx-core-v3-6"): ["05b555b38483c65d"]},
    )
    assert already_result["skipped"][0]["reason"] == "already_contains_semantic_detail"


def test_apply_semantic_title_repairs_verifies_success_and_reports_failure(monkeypatch):
    repair = {"key": "RHAI-1", "current_summary": "old", "desired_summary": "new"}
    monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: {"key": "RHAI-1"})
    monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: {"summary": "new"})
    assert mod.apply_semantic_title_repairs([repair])["updated"][0]["status"] == "updated"
    monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: {"error": "unavailable"})
    assert mod.apply_semantic_title_repairs([repair])["failed"][0]["status"] == "failed"
    monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: {})
    monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: {"summary": "different"})
    assert "verification" in mod.apply_semantic_title_repairs([repair])["failed"][0]["error"]


def test_semantic_repair_helpers_cover_already_present_ambiguous_and_fallback_paths():
    assert mod._append_semantic_details_to_summary("summary", "rule", []) == "summary"
    assert mod._append_semantic_details_to_summary("rule (detail)", "rule", ["detail"]) == "rule (detail)"
    assert mod._append_semantic_details_to_summary("unrelated", "rule", ["detail"]) == "unrelated (detail)"
    violation = _violation(rule="rule.semantic", semantic_details=["detail"])
    label = mod.build_violation_label("rhoai-3.6", "odh-ogx-core-v3-6", "rule.semantic")
    ticket = {"key": "RHAI-1", "summary": "rule (detail)", "status": "Open", "labels": [label]}
    result = mod.plan_semantic_title_repairs(
        [violation], [ticket, {**ticket, "key": "RHAI-2", "summary": "old"}], CATALOG, "rhoai-3.6", {}
    )
    assert any(item["reason"] == "ambiguous_open_tickets" for item in result["skipped"])


def test_build_and_apply_title_repair_preview(monkeypatch, tmp_path):
    context = {"application": {"release": "rhoai-3.6"}, "environment": "prod"}
    monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, context))
    monkeypatch.setattr(mod, "_load_coverage_violations", lambda _run_dir: [_violation()])
    monkeypatch.setattr(mod, "_load_catalog", lambda: CATALOG)
    monkeypatch.setattr(mod, "_load_semantic_detail_lookup", lambda _run_dir: ({}, {}, "digest"))
    monkeypatch.setattr(
        mod,
        "discover_conforma_tickets",
        lambda **kwargs: [],
    )
    preview = mod._build_title_repair_preview()
    assert preview["open_tickets_only"] is True
    assert preview["preview_fingerprint"] == mod._title_repair_fingerprint(preview)
    updates = []
    monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: updates.append(kwargs))
    monkeypatch.setattr(mod, "apply_semantic_title_repairs", lambda repairs: {"updated": [], "failed": []})
    assert mod._apply_title_repair_preview(tmp_path, context, preview)["preview_id"] == preview["preview_id"]
    assert updates


def test_title_repair_preview_rejects_missing_changed_and_tampered_source(monkeypatch, tmp_path):
    preview = {
        "preview_id": "id",
        "preview_fingerprint": "bad",
        "source_yaml_sha256": "digest",
        "repairs": [],
        "skipped": [],
    }
    with pytest.raises(mod.JiraCreationPreviewError, match="source YAML"):
        mod._apply_title_repair_preview(tmp_path, {}, preview)
    monkeypatch.setattr(mod, "_load_semantic_detail_lookup", lambda _run_dir: ({}, {}, "different"))
    with pytest.raises(mod.JiraCreationPreviewError, match="source YAML changed"):
        mod._apply_title_repair_preview(tmp_path, {}, preview)
    monkeypatch.setattr(mod, "_load_semantic_detail_lookup", lambda _run_dir: ({}, {}, "digest"))
    with pytest.raises(mod.JiraCreationPreviewError, match="fingerprint"):
        mod._apply_title_repair_preview(tmp_path, {}, preview)


def test_validate_preview_rejects_source_validation_failures(monkeypatch, tmp_path):
    _run_dir, preview, context, _updates = _run_preview(monkeypatch, tmp_path, tickets=[], violations=[_violation()])
    monkeypatch.setattr(
        mod, "_load_semantic_detail_lookup", lambda _run_dir: (_ for _ in ()).throw(RuntimeError("bad"))
    )
    with pytest.raises(mod.JiraCreationPreviewError, match="source YAML"):
        mod.validate_jira_creation_preview(_run_dir, context)
    monkeypatch.setattr(mod, "_load_semantic_detail_lookup", lambda _run_dir: ({}, {}, "different"))
    with pytest.raises(mod.JiraCreationPreviewError, match="source YAML changed"):
        mod.validate_jira_creation_preview(_run_dir, context)


def test_match_records_related_ticket_when_required_management_labels_are_missing():
    ticket = {
        **OPEN_TICKET,
        "labels": ["conforma", "conforma-violation"],
        "summary": "Conforma violation: rpm_signature.allowed:1234567890abcdef in odh-ogx-core-v3-6",
    }
    result = mod.match_violation_to_tickets(_violation(), [ticket], analyzed_release="rhoai-3.6")
    assert result["existing"] is None
    assert result["related_issues"] == [ticket]


def test_match_excludes_conforma_exception_tickets_from_violation_management():
    ticket = {**OPEN_TICKET, "labels": [*OPEN_TICKET["labels"], "conforma-exception-ai-skill"]}
    result = mod.match_violation_to_tickets(_violation(), [ticket], analyzed_release="rhoai-3.6")
    assert result["existing"] is None
    assert result["related_issues"] == [ticket]


def test_create_verification_rejects_malformed_create_and_read_results(monkeypatch):
    monkeypatch.setattr(mod.jira_ops, "create_issue", lambda **kwargs: None)
    malformed = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")
    assert malformed["error"] == "Jira create result was malformed"

    monkeypatch.setattr(mod.jira_ops, "create_issue", lambda **kwargs: {})
    missing_key = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")
    assert missing_key["error"] == "Jira create result did not contain a ticket key"

    monkeypatch.setattr(
        mod.jira_ops,
        "create_issue",
        lambda **kwargs: {"key": "RHAI-1", "url": "https://jira/RHAI-1"},
    )
    monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: None)
    malformed_read = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")
    assert malformed_read["verification_error"] == "Jira verification result was malformed"
    assert malformed_read["created"]["status_ok"] is False


def test_match_skips_confirmed_ticket_without_component_overlap(monkeypatch):
    monkeypatch.setattr(mod, "components_overlap", lambda *args: False)
    result = mod.match_violation_to_tickets(_violation(), [OPEN_TICKET], analyzed_release="rhoai-3.6")
    assert result == {"existing": None, "prior_issues": []}


def test_ticket_with_matching_rule_but_no_component_overlap_is_not_active():
    ticket = {"summary": "Conforma violation: rpm_signature.allowed:1234567890abcdef", "components": []}
    assert mod._ticket_has_active_violation(ticket, [_violation()]) is False


def test_title_repair_commands_preview_and_apply(monkeypatch, tmp_path, capsys):
    preview = {
        "preview_id": "preview",
        "status": "jira_title_repair_pending_confirmation",
        "repairs": [],
        "skipped": [],
    }
    context = {"steps": {"jira_title_repair": {"preview": preview}}}
    monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, context))
    monkeypatch.setattr(mod, "_build_title_repair_preview", lambda: preview)
    updates = []
    monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: updates.append(kwargs))
    assert mod.cmd_repair_conforma_titles(False) == 0
    assert "open-ticket" in capsys.readouterr().out
    monkeypatch.setattr(mod, "_apply_title_repair_preview", lambda *args: {"updated": [], "failed": []})
    assert mod.cmd_repair_conforma_titles(True) == 0
    monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {"steps": {}}))
    with pytest.raises(mod.JiraCreationPreviewError, match="No title-repair preview"):
        mod.cmd_repair_conforma_titles(True)


def test_main_dispatches_title_repair_command(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["conforma_jira_ticket_ops.py", "repair-conforma-titles", "--dry-run"])
    monkeypatch.setattr(mod, "cmd_repair_conforma_titles", lambda apply: 7 if not apply else 8)
    assert mod.main() == 7


def test_prefill_url_includes_lookup_semantic_detail(monkeypatch, capsys):
    monkeypatch.setattr(mod, "_load_catalog", lambda: CATALOG)
    monkeypatch.setattr(mod, "resolve_target_version", lambda release: release)
    monkeypatch.setattr(mod.conforma_context_ops, "discover_run_dir", lambda explicit=None: Path("/tmp/run"))
    monkeypatch.setattr(
        mod.conforma_context_ops,
        "load",
        lambda run_dir: {"environment": "stage", "application": {"release": "rhoai-3.6"}},
    )
    monkeypatch.setattr(
        mod.component_catalog_ops,
        "resolve_jira_components",
        lambda names, catalog: {n: "AI-Guardrails" for n in names},
    )
    monkeypatch.setattr(
        mod,
        "_load_semantic_detail_lookup",
        lambda run_dir: ({("hermetic_task.hermetic", "odh-ogx-core"): ["detail", "detail"]}, {}, "digest"),
    )
    assert mod.cmd_prefill_url("hermetic_task.hermetic", "odh-ogx-core", "10350") == 0
    assert "hermetic_task.hermetic+%28detail%29" in capsys.readouterr().out

    def test_falls_back_to_all_components(self):
        violation = _violation(uncovered_components=[])
        result = mod.match_violation_to_tickets(violation, [OPEN_TICKET])
        assert result["existing"]["key"] == "RHOAIENG-80001"

    def test_release_gate_rejects_possible_match(self):
        ticket = {
            **OPEN_TICKET,
            "target_versions": ["RHOAI 3.7"],
            "summary": OPEN_TICKET["summary"].replace("odh-ogx-core-v3-6", "odh-ogx-core-v3-7"),
            "description": OPEN_TICKET["description"]
            .replace("odh-ogx-core-v3-6", "odh-ogx-core-v3-7")
            .replace("rhoai-3.6", "rhoai-3.7"),
        }
        result = mod.match_violation_to_tickets(_violation(), [ticket], analyzed_release="rhoai-3.6")
        assert result == {"existing": None, "prior_issues": []}

    def test_rule_match_still_requires_component_overlap(self):
        ticket = {
            "summary": "Conforma violation: rpm_signature.allowed:1234567890abcdef",
            "description": "",
            "components": ["Other"],
            "status": "Open",
        }
        result = mod.match_violation_to_tickets(
            _violation(uncovered_components=["missing"], all_components=["missing"], jira_components=["Unknown"]),
            [ticket],
        )
        assert result == {"existing": None, "prior_issues": []}


class TestC14EvidenceGate:
    def test_empty_release_has_no_version_evidence(self):
        assert mod._version_evidence(OPEN_TICKET, "") == []

    def test_component_identity_and_release_mismatches_are_rejected(self):
        unrelated = {
            **OPEN_TICKET,
            "summary": "manual ticket for another-component-v3-6",
            "description": "Components: another-component-v3-6",
            "components": [],
        }
        wrong_release = {
            **OPEN_TICKET,
            "summary": "manual ticket for odh-ogx-core-v3-7",
            "description": "Components: odh-ogx-core-v3-7",
            "components": [],
            "target_versions": [],
        }
        assert mod.classify_ticket_evidence(unrelated, _violation(), "rhoai-3.6")["component_match"] is False
        assert mod.classify_ticket_evidence(wrong_release, _violation(), "rhoai-3.6")["component_match"] is False

    def test_versioned_component_and_target_version_confirm_match(self):
        ticket = {
            **OPEN_TICKET,
            "summary": "Conforma violation: rpm_signature.allowed:1234567890abcdef in odh-ogx-core-v3-6-ea-2",
            "description": "Components: odh-ogx-core-v3-6-ea-2",
            "target_versions": ["RHOAI 3.6"],
        }
        result = mod.classify_ticket_evidence(ticket, _violation(), "rhoai-3.6-ea.2")
        assert result["classification"] == "confirmed_conforma_violation"
        assert result["component_match"] is True
        assert result["version_match"] is True

    def test_unversioned_component_needs_separate_matching_version(self):
        ticket = {
            **OPEN_TICKET,
            "summary": "Conforma violation: rpm_signature.allowed:1234567890abcdef in odh-ogx-core",
            "description": "Components: odh-ogx-core",
            "target_versions": ["RHOAI 3.6"],
        }
        result = mod.classify_ticket_evidence(ticket, _violation(), "rhoai-3.6")
        assert result["classification"] == "confirmed_conforma_violation"

    def test_missing_or_future_version_cannot_confirm_match(self):
        historical = {
            **OPEN_TICKET,
            "summary": OPEN_TICKET["summary"].replace("-v3-6", ""),
            "description": "Conforma violation: rpm_signature.allowed:1234567890abcdef\nComponents: odh-ogx-core",
        }
        missing = mod.classify_ticket_evidence({**historical, "target_versions": []}, _violation(), "rhoai-3.6-ea.2")
        future = mod.classify_ticket_evidence(
            {**historical, "target_versions": ["RHOAI 3.7"]}, _violation(), "rhoai-3.6-ea.2"
        )
        assert missing["classification"] == "possible_conforma_related"
        assert "version_match" in missing["missing_evidence"]
        assert future["classification"] == "possible_conforma_related"
        assert future["version_match"] is False

    def test_comment_can_supply_rule_component_and_version_evidence(self):
        ticket = {
            "key": "RHOAIENG-99",
            "summary": "Conforma follow-up",
            "description": "",
            "status": "Open",
            "labels": [],
            "comments": [
                {
                    "body": "rpm_signature.allowed:1234567890abcdef affects odh-ogx-core-v3-6-ea-2",
                }
            ],
            "target_versions": [],
        }
        result = mod.classify_ticket_evidence(ticket, _violation(), "rhoai-3.6-ea.2")
        assert result["classification"] == "confirmed_conforma_violation"
        assert any(item["field"] == "comments" for item in result["version_evidence"])

    def test_history_and_jira_component_can_supply_evidence(self):
        ticket = {
            "summary": "manual remediation",
            "description": "",
            "components": ["AI-Guardrails"],
            "target_versions": ["RHOAI 3.6"],
            "history": [{"items": [{"field": "summary", "to": "hermetic_task.hermetic"}]}],
        }
        violation = {**_violation(), "rule": "hermetic_task.hermetic", "uncovered_components": []}
        result = mod.classify_ticket_evidence(ticket, violation, "rhoai-3.6")
        assert result["classification"] == "confirmed_conforma_violation"
        assert result["component_evidence"][0]["field"] == "jira_components"

    def test_unparseable_release_and_field_errors_are_reported(self):
        result = mod.classify_ticket_evidence(
            {
                "summary": "unrelated",
                "description": "",
                "field_errors": ["versions unavailable"],
                "target_versions": ["not-a-release"],
            },
            _violation(),
            "rhoai-3.6",
        )
        assert result["classification"] == "unrelated"
        assert "versions unavailable" in result["missing_evidence"]


class TestC14CandidateDetails:
    def test_candidate_details_record_direct_references_and_access_failures(self, monkeypatch):
        calls = []

        def search(jql, **kwargs):
            calls.append(jql)
            if jql.startswith("key in"):
                return {
                    "issues": [{**OPEN_TICKET, "key": "RHOAIENG-2"}],
                    "total": 1,
                    "pages": [{"page": 0, "count": 1, "is_last": True, "has_next_page_token": False}],
                    "complete": True,
                }
            return {
                "issues": [dict(OPEN_TICKET), {"summary": "missing key"}],
                "total": 2,
                "pages": [{"page": 0, "count": 2, "is_last": True, "has_next_page_token": False}],
                "complete": True,
            }

        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", search)
        monkeypatch.setattr(
            mod.conforma_mr_ops,
            "discover_jira_references",
            lambda: [{"key": "RHOAIENG-2", "source": "merge_request"}],
        )
        monkeypatch.setattr(mod.jira_ops, "get_comments", lambda key: {"ok": False, "error": "denied"})
        monkeypatch.setattr(mod.jira_ops, "get_issue_history", lambda key: {"ok": False, "error": "hidden"})
        result = mod.discover_conforma_candidates([_violation()], "rhoai-3.6", include_details=True)
        assert {ticket["key"] for ticket in result["tickets"]} == {"RHOAIENG-80001", "RHOAIENG-2"}
        direct = next(ticket for ticket in result["tickets"] if ticket["key"] == "RHOAIENG-2")
        assert "direct_reference" in direct["match_sources"]
        assert direct["comment_evidence_status"] == "unavailable"
        assert direct["history_evidence_status"] == "unavailable"
        assert len(result["audit"]) == 5
        assert len(calls) == 5

    def test_incomplete_candidate_pass_is_a_hard_error(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "search_issues_paginated",
            lambda *args, **kwargs: {
                "issues": [],
                "total": 1,
                "pages": [],
                "complete": False,
            },
        )
        monkeypatch.setattr(mod.conforma_mr_ops, "discover_jira_references", lambda: [])
        with pytest.raises(RuntimeError, match="candidate pass incomplete"):
            mod.discover_conforma_candidates([_violation()], "rhoai-3.6")

    def test_unknown_project_and_unsupported_mapping_fields_are_rejected(self, monkeypatch):
        with pytest.raises(ValueError, match="No Jira field mapping"):
            mod.discover_conforma_candidates([_violation()], "rhoai-3.6", projects=["UNKNOWN"])

        monkeypatch.setattr(
            mod.conforma_jira_mapping_ops,
            "load_project_mapping",
            lambda: {
                "mapping_version": "test",
                "projects": {"RHOAIENG": {"field_paths": {"unsupported": ["fields.foo"]}}},
            },
        )
        with pytest.raises(ValueError, match="Unsupported Jira mapping field"):
            mod.discover_conforma_candidates([_violation()], "rhoai-3.6", projects=["RHOAIENG"])

    def test_direct_reference_pass_requires_complete_results_and_keys(self, monkeypatch):
        def incomplete_direct(jql, **kwargs):
            if jql.startswith("key in"):
                return {"issues": [], "total": 1, "pages": [], "complete": False}
            return {"issues": [], "total": 0, "pages": [], "complete": True}

        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", incomplete_direct)
        monkeypatch.setattr(
            mod.conforma_mr_ops,
            "discover_jira_references",
            lambda: [{"key": "RHOAIENG-2", "source": "merge_request"}],
        )
        with pytest.raises(RuntimeError, match="direct_reference"):
            mod.discover_conforma_candidates([_violation()], "rhoai-3.6")

        def missing_direct_key(jql, **kwargs):
            return {
                "issues": [{"summary": "missing key"}] if jql.startswith("key in") else [],
                "total": 1 if jql.startswith("key in") else 0,
                "pages": [],
                "complete": True,
            }

        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", missing_direct_key)
        result = mod.discover_conforma_candidates([_violation()], "rhoai-3.6")
        assert result["tickets"] == []

    def test_returned_ticket_without_a_known_project_mapping_is_explicitly_incomplete(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "search_issues_paginated",
            lambda *args, **kwargs: {
                "issues": [{"key": "UNKNOWN-1"}],
                "total": 1,
                "pages": [],
                "complete": True,
            },
        )
        monkeypatch.setattr(mod.conforma_mr_ops, "discover_jira_references", lambda: [])
        result = mod.discover_conforma_candidates([_violation()], "rhoai-3.6")
        ticket = result["tickets"][0]
        assert ticket["jira_field_mapping_status"] == "unavailable"
        assert "No Jira field mapping exists for returned ticket project UNKNOWN" in ticket["field_errors"]

    def test_evidence_records_label_rule_component_and_direct_reference_sources(self, monkeypatch):
        ticket = {
            **OPEN_TICKET,
            "merge_request_references": [{"key": OPEN_TICKET["key"], "source": "merge_request"}],
        }
        monkeypatch.setattr(mod, "discover_conforma_tickets", lambda **kwargs: [ticket])
        evidence = mod.discover_conforma_evidence([_violation()], "rhoai-3.6")
        assert evidence[0]["match_sources"] == ["component_version", "direct_reference", "label", "rule_text"]

    def test_independent_ticket_discovery_attaches_audit(self, monkeypatch):
        audit = [{"pass": "label", "complete": True}]
        monkeypatch.setattr(
            mod,
            "discover_conforma_candidates",
            lambda *args, **kwargs: {"tickets": [dict(OPEN_TICKET)], "audit": audit},
        )
        tickets = mod.discover_conforma_tickets(violations=[_violation()], release="rhoai-3.6", independent=True)
        assert tickets[0]["discovery_audit"] == audit

    def test_legacy_discovery_marks_unknown_returned_project_incomplete(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "search_issues", lambda *args, **kwargs: {"issues": [{"key": "UNKNOWN-1"}]})
        tickets = mod.discover_conforma_tickets()
        assert tickets[0]["jira_field_mapping_status"] == "unavailable"

    def test_unmapped_project_cannot_be_confirmed_by_advisory_evidence(self):
        ticket = {
            **OPEN_TICKET,
            "jira_field_mapping_status": "unavailable",
            "field_errors": ["mapping unavailable"],
        }
        result = mod.classify_ticket_evidence(ticket, _violation(), "rhoai-3.6")
        assert result["classification"] == "possible_conforma_related"
        assert "jira_field_mapping" in result["missing_evidence"]

    def test_evidence_adjudicator_can_confirm_only_after_gate(self, monkeypatch):
        ticket = {
            "summary": "manual follow-up for odh-ogx-core-v3-6",
            "description": "Target RHOAI 3.6",
            "target_versions": [],
        }
        monkeypatch.setattr(mod, "discover_conforma_tickets", lambda **kwargs: [ticket])
        result = mod.discover_conforma_evidence(
            [_violation(rule="not-extracted")],
            "rhoai-3.6",
            adjudicator=lambda payload: {
                "decision": "violation",
                "confidence": "high",
                "evidence_references": ["summary"],
            },
        )
        assert result[0]["classification"] == "confirmed_conforma_violation"
        assert result[0]["adjudication"]["status"] == "adjudicated_violation"

    def test_single_ticket_audit_confirms_unlabelled_freeform_evidence(self, monkeypatch):
        ticket = {
            "key": "RHOAIENG-70681",
            "summary": "Conforma violation: rpm_packages.unique_version in guardrails-detectors HuggingFace runtime",
            "description": (
                "The odh-guardrails-detector-huggingface-runtime-rhel9 component fails "
                "rpm_packages.unique_version on rhoai-3.5-ea.2."
            ),
            "status": "Closed",
            "labels": [],
            "components": [],
            "fix_versions": [],
            "target_versions": [],
            "affected_versions": [],
        }
        monkeypatch.setattr(mod.jira_ops, "search_issues", lambda *args, **kwargs: {"issues": [dict(ticket)]})
        monkeypatch.setattr(mod.jira_ops, "get_comments", lambda key: {"ok": True, "comments": []})
        monkeypatch.setattr(mod.jira_ops, "get_issue_history", lambda key: {"ok": True, "history": []})
        result = mod.audit_ticket_evidence(
            "RHOAIENG-70681",
            {
                "rule": "rpm_packages.unique_version",
                "uncovered_components": ["odh-guardrails-detector-huggingface-runtime-v3-5-ea-2"],
                "jira_components": [],
            },
            "rhoai-3.5-ea.2",
        )
        assert result["status"] == "audited"
        assert result["ticket"]["labels"] == []
        assert result["evidence"]["classification"] == "confirmed_conforma_violation"

    def test_single_ticket_audit_reports_not_found(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "search_issues", lambda *args, **kwargs: {"issues": []})
        assert mod.audit_ticket_evidence("RHOAIENG-1", _violation(), "rhoai-3.6") == {
            "key": "RHOAIENG-1",
            "status": "not_found",
            "evidence": None,
        }


class TestGroupComponentsByJira:
    def test_groups_by_jira_component_and_team(self, monkeypatch):
        monkeypatch.setattr(
            mod.component_catalog_ops,
            "resolve_jira_components",
            lambda names, catalog: {"odh-ogx-core": "AI-Guardrails", "odh-vllm": "AI Serving"},
        )
        groups = mod.group_components_by_jira(["odh-ogx-core", "odh-vllm"], CATALOG)
        by_jc = {g["jira_component"]: g for g in groups}
        assert by_jc["AI-Guardrails"]["konflux_components"] == ["odh-ogx-core"]
        assert by_jc["AI-Guardrails"]["team"] == "AI-Guardrails"
        assert by_jc["AI Serving"]["konflux_components"] == ["odh-vllm"]
        assert by_jc["AI Serving"]["team"] == "Serving"

    def test_multiple_components_same_group(self, monkeypatch):
        monkeypatch.setattr(
            mod.component_catalog_ops,
            "resolve_jira_components",
            lambda names, catalog: {"a": "J", "b": "J"},
        )
        groups = mod.group_components_by_jira(["a", "b"], CATALOG)
        assert groups == [{"jira_component": "J", "team": None, "konflux_components": ["a", "b"]}]

    def test_unmapped_fallback(self, monkeypatch):
        monkeypatch.setattr(
            mod.component_catalog_ops,
            "resolve_jira_components",
            lambda names, catalog: {"odh-unknown": None},
        )
        groups = mod.group_components_by_jira(["odh-unknown"], CATALOG)
        assert groups == [{"jira_component": None, "team": None, "konflux_components": ["odh-unknown"]}]


class TestTeamForComponent:
    def test_dict_component_name(self):
        assert mod._team_for_component("AI-Guardrails", CATALOG) == "AI-Guardrails"

    def test_string_component_name_uses_org(self):
        assert mod._team_for_component("AI Serving", CATALOG) == "Serving"

    def test_unknown_or_none(self):
        assert mod._team_for_component("Nope", CATALOG) is None
        assert mod._team_for_component(None, CATALOG) is None

    def test_string_component_entry_skipped_until_dict_match(self):
        catalog = [
            {"konflux_components": ["a"], "jira_components": ["Other"], "team": "Wrong"},
            {"konflux_components": ["b"], "jira_components": [{"name": "Target"}], "team": "Right"},
        ]
        assert mod._team_for_component("Target", catalog) == "Right"


class TestResolveTargetVersion:
    def test_empty_release_returns_none(self):
        assert mod.resolve_target_version("") is None

    def test_matches_release_to_available_jira_display_name(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "get_client",
            lambda: SimpleNamespace(project_versions=lambda project: [SimpleNamespace(name="3.6 GA RHOAI RELEASE")]),
        )
        assert mod.resolve_target_version(" rhoai-3.6 ") == "3.6 GA RHOAI RELEASE"

    def test_matches_ea_release_to_available_jira_display_name(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "get_client",
            lambda: SimpleNamespace(
                project_versions=lambda project: [
                    SimpleNamespace(name="3.6 EA2 RHAII RELEASE"),
                    SimpleNamespace(name="3.6 EA2 RHELAI RELEASE"),
                    SimpleNamespace(name="3.6 EA2 RHOAI RELEASE"),
                ]
            ),
        )
        assert mod.resolve_target_version("rhoai-3.6-ea.2") == "3.6 EA2 RHOAI RELEASE"

    def test_noncanonical_target_version_is_not_selected(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "get_client",
            lambda: SimpleNamespace(project_versions=lambda project: [SimpleNamespace(name="3.6 EA2 R")]),
        )
        with pytest.raises(RuntimeError, match="No Jira Target Version value matches"):
            mod.resolve_target_version("rhoai-3.6-ea.2")

    def test_target_version_no_match_fails_closed(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "get_client",
            lambda: SimpleNamespace(project_versions=lambda project: [SimpleNamespace(name="3.5 GA RELEASE")]),
        )
        with pytest.raises(RuntimeError, match="No Jira Target Version value matches"):
            mod.resolve_target_version("rhoai-3.6-ea.2")

    def test_target_version_ambiguous_match_fails_closed(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "get_client",
            lambda: SimpleNamespace(
                project_versions=lambda project: [
                    SimpleNamespace(name="3.6 EA2 RHOAI RELEASE"),
                    SimpleNamespace(name="3.6 ea2 rhoai release"),
                ]
            ),
        )
        with pytest.raises(RuntimeError, match="Multiple Jira Target Version values"):
            mod.resolve_target_version("rhoai-3.6-ea.2")


class TestBuildTicketDescription:
    def test_creation_adf_places_checklist_between_header_and_body(self):
        prepared = mod.prepare_violation_groups(_violation(), [], CATALOG, "rhoai-3.6", semantic_detail_lookup={})
        group = prepared["groups"][0]
        result = mod._prepare_creation_group(
            prepared,
            group,
            _violation(),
            "rhoai-3.6",
            "prod",
            "rhoai-3.6",
        )
        content = result["creation"]["description_adf"]["content"]
        heading_index = next(
            index for index, node in enumerate(content) if mod.jira_checklist_ops._heading_matches(node)
        )
        table_index = heading_index + 1
        body_index = next(
            index
            for index, node in enumerate(content)
            if "".join(mod.jira_checklist_ops._text_values(node)) == "Violation details:"
        )

        assert table_index == 6
        assert content[table_index]["type"] == "table"
        assert body_index > table_index

    def test_full_description(self):
        text = mod.build_ticket_description(
            rule="r.x",
            release="rhoai-3.6",
            environment="prod",
            konflux_components=["a", "b"],
            jira_component="JComp",
            team="TeamX",
            violation_details="details here",
            source_csv_url="https://example.com/report.csv",
            prior_issues=[{"key": "PSX-1", "status": "Closed"}],
        )
        assert "Conforma violation: r.x" in text
        assert "Release: rhoai-3.6" in text
        assert "Environment: prod" in text
        assert "Konflux components: a, b" in text
        assert "Jira component: JComp" in text
        assert "Owning team/org: TeamX" in text
        assert "details here" in text
        assert "Source report: https://example.com/report.csv" in text
        assert "Relates to prior issue:" in text
        assert "PSX-1 (Closed)" in text
        assert "Created by 'conforma_jira_ticket_ops.py' on " in text

    def test_optional_sections_omitted(self):
        text = mod.build_ticket_description(
            rule="r.x",
            release="rhoai-3.6",
            environment="prod",
            konflux_components=["a"],
            jira_component=None,
            team=None,
            violation_details="",
            source_csv_url="",
            prior_issues=[],
        )
        assert "Jira component" not in text
        assert "Owning team" not in text
        assert "Source report" not in text
        assert "Relates to prior issue" not in text

    def test_source_report_details_use_shared_presentation(self):
        text = mod.build_ticket_description(
            rule="rule.x",
            release="rhoai-3.6",
            environment="prod",
            konflux_components=["component"],
            jira_component=None,
            team=None,
            violation_details=mod.format_violation_source_details(
                descriptions=["Description"], messages=["Message"], solution="Solution"
            ),
            source_csv_url="",
            prior_issues=[],
            semantic_details=["semantic detail"],
        )
        assert "Conforma violation: rule.x (semantic detail)" in text
        assert "**Description** (from source report):" in text
        assert "- Message" in text
        assert "**Solution** (from source report): Solution" in text


def test_creation_footer_matches_monitoring_convention(monkeypatch):
    monkeypatch.setattr(mod.getpass, "getuser", lambda: "alice")
    monkeypatch.setattr(mod.socket, "gethostname", lambda: "builder")
    for name in ("CI_JOB_URL", "GITLAB_JOB_URL", "CI_PIPELINE_URL", "GITLAB_RUN_URL"):
        monkeypatch.delenv(name, raising=False)
    assert mod.creation_footer() == "Created by 'conforma_jira_ticket_ops.py' on alice@builder"
    monkeypatch.setenv("CI_JOB_URL", "https://gitlab/job/1")
    monkeypatch.setenv("GITLAB_JOB_URL", "https://gitlab/job/2")
    assert mod.creation_footer().endswith("GitLab job: https://gitlab/job/1")
    monkeypatch.delenv("CI_JOB_URL")
    assert mod.creation_footer().endswith("GitLab job: https://gitlab/job/2")
    monkeypatch.delenv("GITLAB_JOB_URL")
    monkeypatch.setenv("CI_PIPELINE_URL", "https://gitlab/pipeline/3")
    assert mod.creation_footer().endswith("GitLab pipeline: https://gitlab/pipeline/3")
    monkeypatch.delenv("CI_PIPELINE_URL")
    monkeypatch.setenv("GITLAB_RUN_URL", "https://gitlab/run/4")
    assert mod.creation_footer().endswith("GitLab run: https://gitlab/run/4")


def test_creation_footer_identity_failures_fall_back(monkeypatch):
    monkeypatch.setattr(mod.getpass, "getuser", lambda: (_ for _ in ()).throw(RuntimeError("no user")))
    monkeypatch.setattr(mod.socket, "gethostname", lambda: (_ for _ in ()).throw(RuntimeError("no host")))
    for name in ("CI_JOB_URL", "GITLAB_JOB_URL", "CI_PIPELINE_URL", "GITLAB_RUN_URL"):
        monkeypatch.delenv(name, raising=False)
    assert mod.creation_footer() == "Created by 'conforma_jira_ticket_ops.py' on unknown@unknown"


class TestBuildCreateFields:
    def test_with_components_and_target_version(self):
        fields = mod.build_create_fields("r.x", ["a"], ["JComp"], "rhoai-3.6", "desc")
        assert fields["project"] == {"key": "RHAI"}
        assert fields["issuetype"] == {"name": "Task"}
        assert fields["labels"] == ["conforma", "conforma-violation"]
        assert fields["priority"] == {"name": "Blocker"}
        assert fields["components"] == [{"name": "JComp"}]
        assert fields[mod.TARGET_VERSION_FIELD] == [{"name": "rhoai-3.6"}]
        assert fields["summary"] == "Conforma violation: r.x in a"
        assert fields["description"] == "desc"

    def test_without_components_and_target_version(self):
        fields = mod.build_create_fields("r.x", ["a"], [], None, "desc")
        assert "components" not in fields
        assert fields[mod.TEAM_FIELD] == mod.TEAM_ID
        assert mod.TARGET_VERSION_FIELD not in fields


class TestBuildPrefillUrl:
    def test_all_params_encoded(self):
        url = mod.build_prefill_url("10350", "r.x", ["a", "b"], ["J Comp"], "rhoai-3.6", "line1\nline2")
        assert url.startswith(f"{JIRA_BASE}/secure/CreateIssueDetails!init.jspa?")
        assert "pid=10350" in url
        assert "issuetype=10014" in url
        assert "priority=Blocker" in url
        assert "labels=conforma%2Cconforma-violation" in url
        assert "components=J+Comp" in url
        assert "customfield_10855=rhoai-3.6" in url
        assert "Conforma+violation" in url
        assert "%0A" in url

    def test_omits_optional_params(self):
        url = mod.build_prefill_url("10350", "r.x", ["a"], [], None, "desc")
        assert "components" not in url
        assert "customfield_10855" not in url

    def test_uses_unique_label_when_release_is_known(self):
        url = mod.build_prefill_url("10350", "hermetic_task.hermetic", ["odh-vllm-v3-6"], [], None, "desc", "rhoai-3.6")
        assert "labels=conforma%2Cconforma-violation%2Cconforma-rhoai-3-6-odh-vllm-hermetic-task-hermetic" in url


class TestUniqueViolationLabels:
    def test_label_is_stable_and_version_stripped(self):
        assert (
            mod.build_violation_label("rhoai-3.6-ea.2", "odh-vllm-v3-6-ea-2", "hermetic_task.hermetic")
            == "conforma-rhoai-3-6-ea-2-odh-vllm-hermetic-task-hermetic"
        )

    def test_related_search_url_uses_exact_label(self):
        url = mod.build_related_search_url("conforma-rhoai-3-6-odh-vllm-hermetic-task-hermetic")
        assert "project%20%3D%20RHAI" in url
        assert "labels%20%3D%20%22conforma-rhoai-3-6-odh-vllm-hermetic-task-hermetic%22" in url


class TestPlanSelfHealLabels:
    def test_missing_conforma_added(self):
        plan = mod.plan_self_heal_labels([{"key": "K-1", "labels": ["x"], "summary": "s"}])
        assert plan == [{"key": "K-1", "add": ["conforma"], "current": ["x"]}]

    def test_violation_gets_both_labels(self):
        plan = mod.plan_self_heal_labels([{"key": "K-1", "labels": [], "summary": "Conforma violation: r in a"}])
        assert plan[0]["add"] == ["conforma", "conforma-violation"]

    def test_legacy_exception_never_gets_violation_label(self):
        plan = mod.plan_self_heal_labels(
            [
                {
                    "key": "K-1",
                    "labels": ["conforma-exception-ai-skill"],
                    "summary": "Conforma violation: r in a",
                }
            ]
        )
        assert plan[0]["add"] == ["conforma"]

    def test_already_labeled_skipped(self):
        tickets = [
            {
                "key": "K-1",
                "labels": ["conforma", "conforma-violation"],
                "summary": "Conforma violation: r in a",
            }
        ]
        assert mod.plan_self_heal_labels(tickets) == []

    def test_confirmed_only_skips_unconfirmed_evidence(self):
        tickets = [
            {
                "key": "K-1",
                "labels": [],
                "summary": "Conforma violation: r in a",
                "c14_evidence": [{"classification": "possible_conforma_related"}],
            }
        ]
        assert mod.plan_self_heal_labels(tickets, confirmed_only=True) == []

    def test_confirmed_only_plans_confirmed_violation_labels(self):
        tickets = [
            {
                "key": "K-1",
                "labels": [],
                "summary": "Conforma violation: r in a",
                "c14_evidence": [{"classification": "confirmed_conforma_violation", "strict_rule_match": True}],
            }
        ]
        plan = mod.plan_self_heal_labels(tickets, confirmed_only=True)
        assert plan[0]["add"] == ["conforma", "conforma-violation"]

    def test_confirmed_only_requires_strict_rule_evidence(self):
        tickets = [
            {
                "key": "RHOAIENG-98977",
                "labels": [],
                "summary": "[Training Kubeflow] Failed test: test_data_science_cluster_healthy",
                "c14_evidence": [
                    {
                        "classification": "confirmed_conforma_violation",
                        "strict_rule_match": False,
                    }
                ],
            }
        ]
        assert mod.plan_self_heal_labels(tickets, confirmed_only=True) == []


# ---------------------------------------------------------------------------
# I/O operations (Jira + catalog mocked)
# ---------------------------------------------------------------------------
class TestDiscoverConformaTickets:
    def test_uses_label_discovery_jql_and_returns_issues(self, monkeypatch):
        captured = {}

        def fake_search(jql, **kwargs):
            captured["jql"] = jql
            captured["fields"] = kwargs.get("fields")
            return _search_result(OPEN_TICKET)

        monkeypatch.setattr(mod.jira_ops, "search_issues", fake_search)
        tickets = mod.discover_conforma_tickets()
        assert [t["key"] for t in tickets] == ["RHOAIENG-80001"]
        assert "project in (RHOAIENG, PSX, OCPEXCEPT, PRODSECRM, RHAI, RHAIENG, AIPCC)" in captured["jql"]
        assert "labels in (conforma, conforma-violation, conforma-exception-ai-skill)" in captured["jql"]
        assert "status" not in captured["jql"]  # all statuses
        assert "key" in captured["fields"] and "target_versions" in captured["fields"]

    def test_propagates_jira_search_error(self, monkeypatch):
        def boom(jql, **kwargs):
            raise mod.jira_ops.JiraSearchError("bad jql", jql)

        monkeypatch.setattr(mod.jira_ops, "search_issues", boom)
        try:
            mod.discover_conforma_tickets(projects=["RHAI"], labels=["conforma"])
            raise AssertionError("expected JiraSearchError")
        except mod.jira_ops.JiraSearchError:
            pass

    def test_adds_rule_component_candidates_for_related_tickets(self, monkeypatch):
        captured = {}

        def fake_search(jql, **kwargs):
            captured["jql"] = jql
            return {"issues": []}

        monkeypatch.setattr(mod.jira_ops, "search_issues", fake_search)
        monkeypatch.setattr(mod.conforma_mr_ops, "discover_jira_references", lambda: [])
        mod.discover_conforma_tickets(violations=[_violation()], release="rhoai-3.6")
        assert 'summary ~ "rpm_signature.allowed"' in captured["jql"]
        assert 'summary ~ "odh-ogx-core"' in captured["jql"]
        assert "conforma-rhoai-3-6-odh-ogx-core-rpm-signature-allowed" in captured["jql"]

    def test_ignores_related_clause_when_rule_or_component_is_empty(self, monkeypatch):
        captured = {}

        def fake_search(jql, **kwargs):
            captured["jql"] = jql
            return {"issues": []}

        monkeypatch.setattr(mod.jira_ops, "search_issues", fake_search)
        monkeypatch.setattr(mod.conforma_mr_ops, "discover_jira_references", lambda: [])
        mod.discover_conforma_tickets(violations=[{"rule": "", "uncovered_components": [""]}])
        assert "summary ~" not in captured["jql"]

    def test_merges_tickets_referenced_by_merge_requests(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "search_issues",
            lambda jql, **kwargs: (
                {"issues": []}
                if "key in" not in jql
                else {"issues": [{"key": "RHOAIENG-88509", "summary": "tracked", "status": "Open"}]}
            ),
        )
        monkeypatch.setattr(
            mod.conforma_mr_ops,
            "discover_jira_references",
            lambda: [{"key": "RHOAIENG-88509", "mr_iid": 22104, "source": "merge_request"}],
        )

        tickets = mod.discover_conforma_tickets(violations=[_violation()], release="rhoai-3.6")

        assert tickets[0]["key"] == "RHOAIENG-88509"
        assert tickets[0]["merge_request_references"][0]["mr_iid"] == 22104

    def test_independent_candidates_merge_pass_sources_and_pagination(self, monkeypatch):
        calls = []

        def fake_search(jql, **kwargs):
            calls.append(jql)
            return {
                "issues": [dict(OPEN_TICKET)],
                "total": 1,
                "complete": True,
                "pages": [{"page": 0, "count": 1, "is_last": True, "has_next_page_token": False}],
            }

        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", fake_search)
        monkeypatch.setattr(mod.conforma_mr_ops, "discover_jira_references", lambda: [])
        result = mod.discover_conforma_candidates([_violation()], "rhoai-3.6")
        assert len(calls) >= 3
        assert result["tickets"][0]["match_sources"] == [
            "component_version",
            "label",
            "rule_label",
            "rule_text",
        ]
        assert all(entry["complete"] is True for entry in result["audit"])

    def test_independent_candidates_do_not_duplicate_direct_reference_source(self, monkeypatch):
        def fake_search(jql, **kwargs):
            return {
                "issues": [dict(OPEN_TICKET), dict(OPEN_TICKET)],
                "total": 1,
                "complete": True,
                "pages": [{"page": 0, "count": 1, "is_last": True, "has_next_page_token": False}],
            }

        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", fake_search)
        monkeypatch.setattr(
            mod.conforma_mr_ops,
            "discover_jira_references",
            lambda: [{"key": OPEN_TICKET["key"], "source": "merge_request"}],
        )
        result = mod.discover_conforma_candidates([_violation()], "rhoai-3.6")
        assert result["tickets"][0]["match_sources"].count("direct_reference") == 1


class TestSelfHealLabels:
    def test_labels_and_verifies(self, monkeypatch):
        tickets = [
            {
                "key": "K-1",
                "labels": ["other"],
                "summary": "Conforma violation: r in a",
            }
        ]
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda key, labels=None: {"key": key, "updated": ["labels"]})
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "labels": ["other", "conforma", "conforma-violation"]},
        )
        actions = mod.self_heal_labels(tickets)
        assert actions == ["labeled K-1 +conforma+conforma-violation"]

    def test_update_error_recorded(self, monkeypatch):
        tickets = [{"key": "K-1", "labels": [], "summary": "s"}]
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda key, labels=None: {"key": key, "error": "boom"})
        actions = mod.self_heal_labels(tickets)
        assert actions == ["label-failed K-1 (add conforma): boom"]

    def test_verification_failure_recorded(self, monkeypatch):
        tickets = [{"key": "K-1", "labels": [], "summary": "s"}]
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda key, labels=None: {"key": key, "updated": ["labels"]})
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "labels": []})
        actions = mod.self_heal_labels(tickets)
        assert actions and "label-verify-failed K-1" in actions[0]

    def test_plan_item_without_matching_ticket_skipped(self, monkeypatch):
        calls = {}
        monkeypatch.setattr(
            mod,
            "plan_self_heal_labels",
            lambda tickets: [{"key": "MISSING", "add": ["conforma"], "current": []}],
        )
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, labels=None: calls.update(key=key) or {},
        )
        assert mod.self_heal_labels([{"key": "K-1", "labels": ["conforma"], "summary": "s"}]) == []
        assert calls == {}


class TestIndependentLabelling:
    def test_label_step_requires_strict_current_violation_evidence(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            mod,
            "_load_context",
            lambda: (tmp_path, {"application": {"release": "rhoai-3.6"}, "environment": "prod"}),
        )
        (tmp_path / "coverage.json").write_text("{}")
        monkeypatch.setattr(mod, "_load_coverage_violations", lambda run_dir: [_violation()])
        confirmed = {
            **OPEN_TICKET,
            "labels": [],
        }
        unrelated_tfa_tickets = [
            {
                "key": "RHOAIENG-99067",
                "summary": "[testops] Failed test: test_cluster_node_healthy",
                "description": "TFA Sign-Off workflow failed for RHOAI 3.6.0-ea.2.",
                "labels": ["test-failed"],
                "components": ["TestOps"],
                "target_versions": [],
            },
            {
                "key": "RHOAIENG-98977",
                "summary": "[Training Kubeflow] Failed test: test_data_science_cluster_healthy",
                "description": "TFA Sign-Off workflow failed for RHOAI 3.6.0.",
                "labels": ["test-failed"],
                "components": ["Training Kubeflow"],
                "target_versions": [],
            },
            {
                "key": "RHOAIENG-98976",
                "summary": "[Serving Orchestration] Failed test: test_data_science_cluster_healthy",
                "description": "TFA Sign-Off workflow failed for RHOAI 3.6.0.",
                "labels": ["test-failed"],
                "components": ["Serving Orchestration"],
                "target_versions": [],
            },
        ]
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [confirmed, *unrelated_tfa_tickets],
        )
        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})

        result = mod.label_conforma_tickets()

        assert [action["key"] for action in result["actions"]] == ["RHOAIENG-80001"]
        assert {record["key"] for record in result["discovery"]} == {
            "RHOAIENG-80001",
            "RHOAIENG-99067",
            "RHOAIENG-98977",
            "RHOAIENG-98976",
        }
        assert all(
            not any(action["key"] == key for action in result["actions"])
            for key in ("RHOAIENG-99067", "RHOAIENG-98977", "RHOAIENG-98976")
        )
        saved = json.loads((tmp_path / "jira_labelling.json").read_text())
        assert saved["discovery"] == result["discovery"]

    def test_zero_label_updates_complete_without_confirmation(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {}))
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [
                {
                    "key": "K-1",
                    "labels": ["conforma", "conforma-violation"],
                    "summary": "Conforma issue",
                }
            ],
        )
        context_update = {}
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "update_step",
            lambda *args, **kwargs: context_update.update(status=args[2]) or {},
        )

        result = mod.label_conforma_tickets()

        assert result["planned"] == 0
        assert result["actions"] == []
        assert "user_question" not in result
        assert context_update["status"] == "completed"
        assert json.loads((tmp_path / "jira_labelling.json").read_text())["planned"] == 0

    def test_read_only_plan_does_not_depend_on_sync_output(self, monkeypatch, tmp_path):
        captured = {}
        monkeypatch.setattr(
            mod,
            "_load_context",
            lambda: (tmp_path, {"application": {"release": "rhoai-3.6"}, "environment": "prod"}),
        )

        def discover(**kwargs):
            captured.update(kwargs)
            return [{"key": "K-1", "labels": [], "summary": "Conforma violation: r in a"}]

        monkeypatch.setattr(mod, "discover_conforma_tickets", discover)
        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})

        result = mod.label_conforma_tickets()

        assert result["apply"] is False
        assert result["actions"] == [{"key": "K-1", "status": "planned", "add": ["conforma", "conforma-violation"]}]
        assert captured == {"violations": None, "release": "rhoai-3.6", "independent": True}
        assert json.loads((tmp_path / "jira_labelling.json").read_text())["planned"] == 1

    def test_read_only_label_preview_names_ticket_and_labels(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {}))
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [{"key": "RHOAIENG-1", "labels": [], "summary": "Conforma issue"}],
        )
        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})

        result = mod.label_conforma_tickets()

        assert "RHOAIENG-1: add labels `conforma`" in result["display"]
        assert result["user_question"]["question_text"] == (
            "Apply these 1 Jira label change(s) to the ticket(s) listed above?"
        )

    def test_unattended_label_preview_has_no_question_and_continues(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            mod,
            "_load_context",
            lambda: (tmp_path, {"execution_mode": "unattended_all_writes"}),
        )
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [{"key": "RHOAIENG-1", "labels": [], "summary": "Conforma issue"}],
        )
        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})

        result = mod.label_conforma_tickets()

        assert result["unattended_action"] == "continue"
        assert "user_question" not in result

    def test_apply_adds_labels_and_set_then_verifies(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            mod,
            "_load_context",
            lambda: (tmp_path, {"application": {"release": "rhoai-3.6"}}),
        )
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [{"key": "K-1", "labels": ["other"], "summary": "Conforma violation: r in a"}],
        )
        calls = []
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, labels=None: calls.append((key, labels)) or {"key": key, "updated": ["labels"]},
        )
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "labels": ["other", "conforma", "conforma-violation"]},
        )
        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})
        _prepare_label_preview_for_apply(monkeypatch)

        result = mod.label_conforma_tickets(apply=True)

        assert calls == [("K-1", ["other", "conforma", "conforma-violation"])]
        assert result["actions"] == [{"key": "K-1", "status": "labeled", "added": ["conforma", "conforma-violation"]}]

    def test_apply_stops_after_label_write_failure(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {}))
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [
                {"key": "K-1", "labels": [], "summary": "Conforma violation: r in a"},
                {"key": "K-2", "labels": [], "summary": "Conforma issue"},
            ],
        )
        calls = []

        def update_issue(key, labels=None):
            calls.append(key)
            return {"key": key, "error": "denied"} if key == "K-1" else {"key": key, "updated": ["labels"]}

        monkeypatch.setattr(mod.jira_ops, "update_issue", update_issue)
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"labels": ["conforma"]})
        step_updates = []
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "update_step",
            lambda *args, **kwargs: step_updates.append((args[2], kwargs)) or {},
        )
        _prepare_label_preview_for_apply(monkeypatch)

        result = mod.label_conforma_tickets(apply=True)

        assert result["actions"] == [{"key": "K-1", "status": "failed", "error": "denied"}]
        assert calls == ["K-1"]
        assert step_updates[-1][0] == "failed"

    def test_existing_coverage_is_loaded_and_apply_records_skip_and_verification_failure(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {"application": {"release": "rhoai-3.6"}}))
        (tmp_path / "coverage.json").write_text(json.dumps({"violations": [_violation()]}))
        monkeypatch.setattr(
            mod,
            "_load_coverage_violations",
            lambda run_dir: [_violation()],
        )
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [{"key": "K-1", "labels": [], "summary": "Conforma violation: r in a"}],
        )
        monkeypatch.setattr(
            mod,
            "plan_self_heal_labels",
            lambda tickets, confirmed_only=False: [{"key": "MISSING", "add": ["conforma"], "current": []}],
        )
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: {"updated": ["labels"]})
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: {"labels": []})
        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})
        _prepare_label_preview_for_apply(monkeypatch)
        result = mod.label_conforma_tickets(apply=True)
        assert result["actions"] == [
            {"key": "MISSING", "status": "skipped", "reason": "ticket not in discovery result"}
        ]

    def test_apply_records_verification_failure(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {}))
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [{"key": "K-1", "labels": [], "summary": "Conforma issue"}],
        )
        monkeypatch.setattr(
            mod,
            "plan_self_heal_labels",
            lambda tickets, confirmed_only=False: [{"key": "K-1", "add": ["conforma"], "current": []}],
        )
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: {"updated": ["labels"]})
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: {"labels": []})
        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})
        _prepare_label_preview_for_apply(monkeypatch)
        result = mod.label_conforma_tickets(apply=True)
        assert result["actions"] == [
            {"key": "K-1", "status": "verification_failed", "expected": ["conforma"], "actual": []}
        ]


class TestCreateViolationTicket:
    def test_creates_with_target_version_and_verifies(self, monkeypatch):
        created_mock = {"key": "RHAI-90000", "url": f"{JIRA_BASE}/browse/RHAI-90000"}
        create_calls = {}
        expected_description = mod.jira_checklist_ops.create_description("desc", ["odh-ogx-core"])

        def fake_create(**kwargs):
            create_calls.update(kwargs)
            return created_mock

        monkeypatch.setattr(mod.jira_ops, "create_issue", fake_create)
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {
                "key": key,
                "labels": ["conforma", "conforma-violation"],
                "priority": "Blocker",
                "security": mod.CONFORMA_JIRA_SECURITY_LEVEL,
                "components": ["AI-Guardrails"],
                "description_adf": expected_description,
                "status": "Refinement",
                mod.TEAM_FIELD: {"id": mod.TEAM_ID, "name": mod.TEAM_DISPLAY_NAME},
            },
        )
        result = mod.create_violation_ticket(
            "r.x", ["odh-ogx-core"], ["AI-Guardrails"], "rhoai-3.6", expected_description
        )
        assert result["created"]["key"] == "RHAI-90000"
        assert result["created"]["labels_ok"] is True
        assert result["created"]["priority_ok"] is True
        assert result["created"]["security_ok"] is True
        assert result["created"]["assignee_ok"] is True
        assert result["created"]["components"] == ["AI-Guardrails"]
        assert result["created"]["team_ok"] is True
        assert result["created"]["status_ok"] is True
        assert result["created"]["observed_team"] == {"id": mod.TEAM_ID, "name": mod.TEAM_DISPLAY_NAME}
        assert result["created"]["observed_status"] == "Refinement"
        assert create_calls["extra_fields"] == {
            mod.TARGET_VERSION_FIELD: [{"name": "rhoai-3.6"}],
            "security": {"name": mod.CONFORMA_JIRA_SECURITY_LEVEL},
            "assignee": None,
            mod.TEAM_FIELD: mod.TEAM_ID,
        }
        assert create_calls["priority"] == "Blocker"
        assert create_calls["labels"] == ["conforma", "conforma-violation"]

    def test_team_or_status_verification_failure_preserves_created_identity(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            lambda **kwargs: {"key": "RHAI-90001", "url": f"{JIRA_BASE}/browse/RHAI-90001"},
        )
        monkeypatch.setattr(mod.jira_ops, "transition_issue", lambda key, name: {"error": "transition denied"})
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {
                "key": key,
                "status": "New",
                mod.TEAM_FIELD: {"id": "different-team"},
            },
        )

        result = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")

        assert result["created"]["key"] == "RHAI-90001"
        assert result["created"]["team_ok"] is False
        assert result["created"]["status_ok"] is False
        assert "transition denied" in result["verification_error"]

    def test_no_target_version_omits_extra_fields(self, monkeypatch):
        create_calls = {}

        def fake_create(**kwargs):
            create_calls.update(kwargs)
            return {"key": "K-2", "url": "u"}

        monkeypatch.setattr(mod.jira_ops, "create_issue", fake_create)
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key})
        result = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")
        assert create_calls["extra_fields"] == {
            "security": {"name": mod.CONFORMA_JIRA_SECURITY_LEVEL},
            "assignee": None,
            mod.TEAM_FIELD: mod.TEAM_ID,
        }
        assert result["created"]["labels_ok"] is False

    def test_create_error_returned(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "create_issue", lambda **kw: {"key": None, "url": None, "error": "no"})
        result = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")
        assert result["created"] is None
        assert result["error"] == "no"

    def test_create_verification_error_is_returned(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            lambda **kwargs: {"key": "K-3", "url": f"{JIRA_BASE}/browse/K-3"},
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"error": "Jira read failed"})
        result = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")
        assert result["created"]["key"] == "K-3"
        assert result["verification_error"] == "Jira read failed"

    @pytest.mark.parametrize("transition_result", [None, {}, {"ok": False, "error": "denied"}])
    def test_malformed_or_failed_transition_is_not_reported_as_success(self, monkeypatch, transition_result):
        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            lambda **kwargs: {"key": "K-transition", "url": f"{JIRA_BASE}/browse/K-transition"},
        )
        monkeypatch.setattr(mod.jira_ops, "transition_issue", lambda key, name: transition_result)
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {
                "labels": ["conforma", "conforma-violation"],
                "priority": "Blocker",
                "security": mod.CONFORMA_JIRA_SECURITY_LEVEL,
                "components": ["AI-Guardrails"],
                "status": "Refinement",
                mod.TEAM_FIELD: {"id": mod.TEAM_ID},
            },
        )

        result = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")

        assert result["created"]["status_ok"] is True
        assert "transition" in result["verification_error"]

    def test_missing_verification_fields_are_not_defaulted_to_success(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            lambda **kwargs: {"key": "K-missing", "url": f"{JIRA_BASE}/browse/K-missing"},
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"labels": []})

        result = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")

        assert result["created"]["team_ok"] is False
        assert result["created"]["status_ok"] is False
        assert result["verification_error"]

    def test_create_verification_rejects_persisted_description_drift(self, monkeypatch):
        created = {}
        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            lambda **kwargs: created.update(kwargs) or {"key": "K-drift", "url": f"{JIRA_BASE}/browse/K-drift"},
        )
        monkeypatch.setattr(mod.jira_ops, "transition_issue", lambda key, name: {"ok": True})

        def get_issue(key, fields=None):
            return {
                "labels": created["labels"],
                "priority": "Blocker",
                "security": mod.CONFORMA_JIRA_SECURITY_LEVEL,
                "components": ["AI-Guardrails"],
                "description_adf": mod.jira_checklist_ops.create_description("Different", ["a"]),
                "status": "Refinement",
                mod.TEAM_FIELD: {"id": mod.TEAM_ID},
            }

        monkeypatch.setattr(mod.jira_ops, "get_issue", get_issue)

        result = mod.create_violation_ticket(
            "r.x", ["a"], ["AI-Guardrails"], None, mod.jira_checklist_ops.create_description("Header", ["a"])
        )

        assert "description" in result["verification_error"]

    @pytest.mark.parametrize(
        "malformed_fields",
        [
            {"labels": {"conforma": True}, "components": []},
            {"labels": ["conforma", "conforma-violation"], "components": [{"name": "Comp"}]},
        ],
    )
    def test_malformed_labels_or_components_fail_closed(self, monkeypatch, malformed_fields):
        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            lambda **kwargs: {"key": "K-malformed", "url": f"{JIRA_BASE}/browse/K-malformed"},
        )
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {
                **malformed_fields,
                "priority": "Blocker",
                "security": mod.CONFORMA_JIRA_SECURITY_LEVEL,
                "status": "Refinement",
                mod.TEAM_FIELD: {"id": mod.TEAM_ID},
            },
        )

        result = mod.create_violation_ticket("r.x", ["a"], ["Comp"], None, "desc")

        assert result["verification_error"]
        assert result["created"]["labels_ok"] is (isinstance(malformed_fields["labels"], list))

    def test_create_priority_verification_failure_is_returned(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            lambda **kwargs: {"key": "K-4", "url": f"{JIRA_BASE}/browse/K-4"},
        )
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {
                "labels": ["conforma", "conforma-violation"],
                "priority": "Major",
                "components": [],
            },
        )
        result = mod.create_violation_ticket("r.x", ["a"], [], None, "desc")
        assert result["created"]["labels_ok"] is True
        assert result["created"]["priority_ok"] is False
        assert result["verification_error"] == (
            "Jira create verification did not confirm labels, priority, security level, unassigned state, Team, Refinement status, components, and description"
        )


class TestReconcileCreatedTicket:
    def test_empty_identity_is_uncertain(self):
        assert mod.reconcile_created_ticket({}) == {
            "status": "uncertain",
            "error": "No deterministic Jira identity available for reconciliation",
        }

    def test_search_exception_is_uncertain(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "search_issues_paginated",
            lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("Jira unavailable")),
        )
        result = mod.reconcile_created_ticket({"summary": "summary"})
        assert result == {"status": "uncertain", "error": "Jira unavailable"}

    def test_search_error_is_uncertain(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "search_issues_paginated",
            lambda *args, **kwargs: {"error": "Jira search failed"},
        )
        result = mod.reconcile_created_ticket({"unique_labels": ["label"]})
        assert result == {"status": "uncertain", "error": "Jira search failed"}

    def test_matching_ticket_is_found(self, monkeypatch):
        captured = {}
        ticket = {
            "key": "K-5",
            "summary": "exact summary",
            "labels": ["label", "other"],
        }

        def search(jql, **kwargs):
            captured["jql"] = jql
            return {"issues": [ticket]}

        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", search)
        result = mod.reconcile_created_ticket({"unique_labels": ["label"], "summary": "exact summary"})
        assert result == {"status": "found", "ticket": ticket}
        assert 'labels in ("label")' in captured["jql"]
        assert 'summary ~ "exact summary"' in captured["jql"]

    def test_mismatched_labels_and_summary_are_absent(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "search_issues_paginated",
            lambda *args, **kwargs: {
                "issues": [
                    {"key": "K-6", "summary": "exact summary", "labels": ["other"]},
                    {"key": "K-7", "summary": "different summary", "labels": ["label"]},
                ]
            },
        )
        result = mod.reconcile_created_ticket({"unique_labels": ["label"], "summary": "exact summary"})
        assert result == {"status": "absent"}

    def test_missing_jira_email_is_terminal_authentication_failure(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "search_issues_paginated",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                ValueError("JIRA_EMAIL is not set. Add to ~/.conforma/.env: JIRA_EMAIL=you@redhat.com")
            ),
        )
        result = mod.create_violation_ticket_with_retries("r.x", ["a"], [], None, "desc", sleep_fn=lambda seconds: None)
        assert result["status"] == "terminal"
        assert result["attempts"] == 0
        assert result["retryable"] is False
        assert "JIRA_EMAIL is not set" in result["error"]

    def test_non_authentication_reconciliation_failure_is_uncertain(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "search_issues_paginated",
            lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("network failure")),
        )
        result = mod.create_violation_ticket_with_retries("r.x", ["a"], [], None, "desc", sleep_fn=lambda seconds: None)
        assert result == {"status": "uncertain", "attempts": 0, "error": "network failure"}

    def test_retry_wrapper_converts_verification_failure_to_uncertain(self, monkeypatch):
        monkeypatch.setattr(mod, "reconcile_created_ticket", lambda group: {"status": "absent"})
        monkeypatch.setattr(
            mod,
            "create_violation_ticket",
            lambda *args, **kwargs: {
                "created": {"key": "K-8"},
                "verification_error": "priority was not persisted",
            },
        )
        result = mod.create_violation_ticket_with_retries("r.x", ["a"], [], None, "desc", sleep_fn=lambda seconds: None)
        assert result == {
            "status": "uncertain",
            "attempts": 1,
            "created": {"key": "K-8"},
            "error": "priority was not persisted",
        }


class TestExtendPartialMatch:
    def test_no_missing_components(self):
        result = mod.extend_partial_match("K-1", [])
        assert result == {"extended": None, "reason": "no missing components"}

    def test_extends_and_comments(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "components": ["Existing"]}
        )
        updates = {}
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, components=None: (
                updates.update(key=key, components=components) or {"key": key, "updated": ["components"]}
            ),
        )
        comments = []
        monkeypatch.setattr(mod.jira_ops, "add_comment", lambda key, body: comments.append((key, body)))
        result = mod.extend_partial_match("K-1", ["New", "Existing"])
        assert result["extended"] == {"key": "K-1", "components_added": ["New", "Existing"]}
        assert updates["components"] == ["Existing", "New"]  # deduped union
        assert comments and comments[0][0] == "K-1" and "New" in comments[0][1]

    def test_update_error(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "components": []})
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda key, components=None: {"key": key, "error": "denied"})
        result = mod.extend_partial_match("K-1", ["New"])
        assert result["extended"] is None
        assert result["error"] == "denied"


class TestLinkTicket:
    def test_success(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "link_issues", lambda a, b, link_type=None: {"ok": True})
        assert mod.link_ticket("A-1", "B-2") is True

    def test_error(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "link_issues", lambda a, b, link_type=None: {"error": "no"})
        assert mod.link_ticket("A-1", "B-2") is False


class TestAddGuideUrlComment:
    def test_comments_each_key(self, monkeypatch):
        calls = []
        monkeypatch.setattr(mod.jira_ops, "add_comment", lambda key, body: calls.append((key, body)) or {"ok": True})
        actions = mod.add_guide_url_comment(["K-1", "K-2"], "https://g.example/x")
        assert actions == ["guide-commented K-1", "guide-commented K-2"]
        assert all("Resolution guide: https://g.example/x" in body for _, body in calls)

    def test_error_is_non_blocking(self, monkeypatch):
        def flaky(key, body):
            if key == "K-1":
                return {"key": key, "ok": False, "error": "denied"}
            raise RuntimeError("network down")

        monkeypatch.setattr(mod.jira_ops, "add_comment", flaky)
        actions = mod.add_guide_url_comment(["K-1", "K-2"], "u")
        assert actions == [
            "guide-comment-failed K-1: denied",
            "guide-comment-failed K-2: network down",
        ]


class TestAuditConformaIndex:
    def test_healthy_ticket_no_gap(self):
        ticket = {
            "key": "K-1",
            "summary": "Conforma violation: r in a",
            "status": "Open",
            "labels": ["conforma", "conforma-violation", "conforma-rhoai-3-6-r-odh-ogx-core"],
            "components": ["J"],
            "priority": "Blocker",
            "target_versions": ["RHOAI 3.6"],
            "assignee": "Bob",
        }
        report = mod.audit_conforma_index([ticket], "rhoai-3.6")
        assert report == {"checked": 1, "gaps": []}

    def test_gaps_detected(self):
        ticket = {
            "key": "K-1",
            "summary": "Conforma violation: r in a",
            "status": "Open",
            "labels": ["conforma-exception-ai-skill"],  # conforma missing
            "components": [],
            "priority": "Medium",
            "target_versions": [],
            "assignee": "",
        }
        report = mod.audit_conforma_index([ticket], "rhoai-3.6")
        gap = report["gaps"][0]
        assert gap["key"] == "K-1"
        assert "conforma" in gap["missing"]
        assert "conforma-violation" not in gap["missing"]  # legacy exception exempt
        assert "components" in gap["missing"]
        assert "priority" in gap["missing"]
        assert "target_versions" in gap["missing"]
        assert any(n.startswith("unassigned") for n in gap["notes"])

    def test_closed_ticket_exempt_note(self):
        ticket = {
            "key": "K-2",
            "summary": "Conforma violation: r in a",
            "status": "Closed",
            "labels": ["conforma", "conforma-violation"],
            "components": ["J"],
            "priority": "Blocker",
            "target_versions": ["RHOAI 3.5"],
            "assignee": "Bob",
        }
        report = mod.audit_conforma_index([ticket], "rhoai-3.6")
        gap = report["gaps"][0]
        assert gap["missing"] == []
        assert any(n.startswith("closed") for n in gap["notes"])

    def test_empty_tickets(self):
        assert mod.audit_conforma_index([], "") == {"checked": 0, "gaps": []}

    def test_violation_without_violation_label_is_reported(self):
        ticket = {
            "key": "K-3",
            "summary": "Conforma violation: r in a",
            "labels": ["conforma"],
            "components": ["J"],
            "priority": "Blocker",
            "target_versions": ["RHOAI 3.6"],
            "assignee": "Bob",
        }
        assert "conforma-violation" in mod.audit_conforma_index([ticket], "rhoai-3.6")["gaps"][0]["missing"]


class TestRepairIndex:
    @pytest.fixture(autouse=True)
    def no_live_target_version_lookup(self, monkeypatch):
        monkeypatch.setattr(mod, "resolve_target_version", lambda release: release or None)

    def _base_ticket(self, **overrides):
        ticket = {
            "key": "K-1",
            "summary": "Conforma violation: rpm_signature.allowed:1234567890abcdef in odh-ogx-core",
            "description": "Components: odh-ogx-core",
            "status": "Open",
            "labels": ["conforma", "conforma-violation"],
            "components": [],
            "priority": "Medium",
        }
        ticket.update(overrides)
        return ticket

    def test_repairs_priority(self, monkeypatch):
        updates = {}
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, priority=None, components=None, extra_fields=None: (
                updates.update(key=key, priority=priority, components=components, extra_fields=extra_fields)
                or {"key": key, "updated": ["priority"]}
            ),
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "labels": ["conforma"]})
        actions = mod.repair_index(
            [self._base_ticket(components=["J"], target_versions=["RHOAI 3.6"])], "rhoai-3.6", []
        )
        assert any(a.startswith("repaired K-1") for a in actions)
        assert updates["priority"] == "Blocker"
        assert updates["extra_fields"] is None  # target already set -> not refilled

    def test_resolves_components_from_catalog(self, monkeypatch):
        updates = {}
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, priority=None, components=None, extra_fields=None: (
                updates.update(components=components) or {"key": key, "updated": ["components"]}
            ),
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "labels": ["conforma"]})
        monkeypatch.setattr(
            mod.component_catalog_ops,
            "resolve_jira_components",
            lambda names, catalog: {n: "AI-Guardrails" for n in names},
        )
        actions = mod.repair_index(
            [self._base_ticket(priority="Blocker", target_versions=["RHOAI 3.6"])], "rhoai-3.6", []
        )
        assert updates["components"] == ["AI-Guardrails"]
        assert any(a.startswith("repaired K-1") for a in actions)

    def test_fills_target_version_when_missing(self, monkeypatch):
        updates = {}
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, priority=None, components=None, extra_fields=None: (
                updates.update(extra_fields=extra_fields) or {"key": key, "updated": [mod.TARGET_VERSION_FIELD]}
            ),
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "labels": ["conforma"]})
        # open ticket without target_versions -> filled from release context
        ticket = self._base_ticket(priority="Blocker", components=["J"], target_versions=[])
        actions = mod.repair_index([ticket], "rhoai-3.6", [])
        assert updates["extra_fields"] == {mod.TARGET_VERSION_FIELD: [{"name": "rhoai-3.6"}]}
        assert any(a.startswith("repaired K-1") for a in actions)

    def test_closed_ticket_exempt_from_target_fill(self, monkeypatch):
        def no_update(*a, **k):
            raise AssertionError("closed ticket must be exempt from fills")

        monkeypatch.setattr(mod.jira_ops, "update_issue", no_update)
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "labels": ["conforma"]})
        # closed ticket: priority/components already fine, only target_versions missing
        # -> the target fill must NOT apply to closed tickets
        ticket = self._base_ticket(status="Closed", priority="Blocker", components=["J"], target_versions=[])
        assert mod.repair_index([ticket], "rhoai-3.6", []) == []

    def test_repair_update_error(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, priority=None, components=None, extra_fields=None: {"key": key, "error": "denied"},
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "labels": ["conforma"]})
        actions = mod.repair_index([self._base_ticket(components=["J"], target_versions=["RHOAI 3.6"])], "", [])
        assert any(a.startswith("repair-failed K-1") for a in actions)

    def test_ticket_without_key_skipped(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("unexpected update")),
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "labels": ["conforma"]})
        assert mod.repair_index([self._base_ticket(key=None)], "", []) == []

    def test_no_gaps_no_update(self, monkeypatch):
        def no_update(*a, **k):
            raise AssertionError("unexpected update")

        monkeypatch.setattr(mod.jira_ops, "update_issue", no_update)
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "labels": ["conforma"]})
        ticket = self._base_ticket(priority="Blocker", components=["J"], target_versions=["RHOAI 3.6"])
        assert mod.repair_index([ticket], "", []) == []


class TestTargetVersionRepairs:
    def test_normalizes_target_version_values(self):
        assert mod._target_version_names(None) == []
        assert mod._target_version_names([]) == []
        assert mod._target_version_names(["3.6 GA RHOAI RELEASE"]) == ["3.6 GA RHOAI RELEASE"]
        assert mod._target_version_names([{"name": "3.6 GA RHOAI RELEASE"}]) == ["3.6 GA RHOAI RELEASE"]
        assert mod._target_version_names("bad") is None
        assert mod._target_version_names([{"id": "1"}]) is None

    def test_updates_empty_open_rhai_target_version_and_verifies(self, monkeypatch):
        reads = iter(
            [
                {"key": "RHAI-1", "status": "In Progress", mod.TARGET_VERSION_FIELD: []},
                {"key": "RHAI-1", mod.TARGET_VERSION_FIELD: [{"name": "3.6 GA RHOAI RELEASE"}]},
            ]
        )
        update = {}
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: next(reads))
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, extra_fields=None: update.update(key=key, extra_fields=extra_fields) or {"key": key},
        )
        result = mod.apply_target_version_repairs({"RHAI-1": "3.6 GA RHOAI RELEASE"})
        assert result == {
            "status": "completed",
            "results": [
                {
                    "key": "RHAI-1",
                    "target_version": "3.6 GA RHOAI RELEASE",
                    "status": "updated",
                    "actual": ["3.6 GA RHOAI RELEASE"],
                }
            ],
        }
        assert update["extra_fields"] == {mod.TARGET_VERSION_FIELD: [{"name": "3.6 GA RHOAI RELEASE"}]}

    def test_unchanged_existing_target_version(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda *args, **kwargs: {"status": "Open", mod.TARGET_VERSION_FIELD: ["3.6 GA RHOAI RELEASE"]},
        )
        result = mod.apply_target_version_repairs({"RHAI-1": "3.6 GA RHOAI RELEASE"})
        assert result["status"] == "completed"
        assert result["results"][0]["status"] == "unchanged"

    @pytest.mark.parametrize(
        ("updates", "error"),
        [
            ({"PSX-1": "3.6 GA RHOAI RELEASE"}, "restricted"),
            ({"RHAI-1": "3.6 EA3 RHOAI RELEASE"}, "canonical"),
        ],
    )
    def test_rejects_unsafe_target_version_repairs(self, monkeypatch, updates, error):
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError()))
        result = mod.apply_target_version_repairs(updates)
        assert result["status"] == "failed"
        assert error in result["results"][0]["error"]

    def test_rejects_read_failures_malformed_data_and_closed_ticket(self, monkeypatch):
        for current, expected in [
            (None, "Could not read"),
            ({"error": "denied"}, "Could not read"),
            ({"field_errors": ["missing"]}, "Could not read"),
            ({"status": "Open", mod.TARGET_VERSION_FIELD: "bad"}, "malformed"),
            ({"status": "Closed", mod.TARGET_VERSION_FIELD: []}, "not open"),
        ]:
            monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, value=current, **kwargs: value)
            result = mod.apply_target_version_repairs({"RHAI-1": "3.6 GA RHOAI RELEASE"})
            assert expected in result["results"][0]["error"]

    def test_rejects_conflicting_existing_target_version(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda *args, **kwargs: {"status": "Open", mod.TARGET_VERSION_FIELD: [{"name": "3.5 GA RHOAI RELEASE"}]},
        )
        result = mod.apply_target_version_repairs({"RHAI-1": "3.6 GA RHOAI RELEASE"})
        assert result["results"][0]["status"] == "failed"
        assert "different Target Version" in result["results"][0]["error"]

    @pytest.mark.parametrize("update_result", [None, {"error": "denied"}, {"key": "RHAI-1"}])
    def test_rejects_failed_or_unverified_updates(self, monkeypatch, update_result):
        reads = iter(
            [
                {"status": "Open", mod.TARGET_VERSION_FIELD: []},
                {"status": "Open", mod.TARGET_VERSION_FIELD: []},
            ]
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: next(reads))
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: update_result)
        result = mod.apply_target_version_repairs({"RHAI-1": "3.6 GA RHOAI RELEASE"})
        assert result["status"] == "failed"
        if update_result == {"key": "RHAI-1"}:
            assert "could not be verified" in result["results"][0]["error"]

    def test_cli_parsing_rejects_malformed_and_duplicate_updates(self):
        with pytest.raises(RuntimeError, match="KEY=VERSION"):
            mod.cmd_repair_target_versions("RHAI-1")
        with pytest.raises(RuntimeError, match="Duplicate"):
            mod.cmd_repair_target_versions("RHAI-1=3.6 GA RHOAI RELEASE,RHAI-1=3.6 EA1 RHOAI RELEASE")

    def test_cli_target_version_repair_prints_result(self, monkeypatch, capsys):
        monkeypatch.setattr(
            mod, "apply_target_version_repairs", lambda updates: {"status": "completed", "updates": updates}
        )
        assert mod.cmd_repair_target_versions("RHAI-1=3.6 GA RHOAI RELEASE") == 0
        assert '"status": "completed"' in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Orchestrators
# ---------------------------------------------------------------------------
def _patch_sync_env(monkeypatch, tmp_path, *, tickets=(), violations, catalog=CATALOG, context=None):
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    if context is None:
        context = {"environment": "prod", "application": {"release": "rhoai-3.6"}}
    source_data = {
        "violation_data": {
            "violations_by_rule": {
                violation["rule"].split(":", 1)[0]: {
                    "violation_code": violation["rule"].split(":", 1)[0],
                    "semantic_violations": [
                        {"detail": detail, "components": list(violation.get("all_components") or [])}
                        for detail in violation.get("semantic_details") or []
                    ],
                }
                for violation in violations
            }
        }
    }
    (run_dir / "violations.yaml").write_text(yaml.safe_dump(source_data), encoding="utf-8")
    context.setdefault("steps", {}).setdefault("parse", {})["violations_yaml"] = "violations.yaml"
    monkeypatch.setattr(mod.conforma_context_ops, "discover_run_dir", lambda explicit=None: run_dir)
    monkeypatch.setattr(mod.conforma_context_ops, "load", lambda run_dir: context)
    monkeypatch.setattr(mod.component_catalog_ops, "load_catalog", lambda *a, **k: list(catalog))
    monkeypatch.setattr(mod, "discover_conforma_tickets", lambda **k: [dict(t) for t in tickets])
    ticket_descriptions = {
        ticket["key"]: ticket.get("description_adf")
        or mod.jira_checklist_ops._description_document(ticket.get("description", ""))
        for ticket in tickets
        if ticket.get("key")
    }

    def get_issue_for_checklist(key, fields=None):
        if fields and "description_adf" in fields:
            ticket = next(ticket for ticket in tickets if ticket.get("key") == key)
            return {
                "key": key,
                "description_adf": ticket_descriptions.get(key),
                "components": list(ticket.get("components") or []),
            }
        return {"key": key, "components": []}

    monkeypatch.setattr(mod.jira_ops, "get_issue", get_issue_for_checklist)
    monkeypatch.setattr(mod, "resolve_target_version", lambda release: release)
    (run_dir / "coverage.json").write_text(json.dumps({"violations": list(violations)}))
    return run_dir


def _prepare_label_preview_for_apply(monkeypatch):
    """Persist the exact read-only label preview before a test invokes apply."""
    run_dir, context = mod._load_context()
    preview = mod.label_conforma_tickets()
    context = deepcopy(context)
    context.setdefault("steps", {}).setdefault("jira_labelling", {})["preview_fingerprint"] = preview[
        "preview_fingerprint"
    ]
    monkeypatch.setattr(mod, "_load_context", lambda: (run_dir, context))
    return preview


def _mock_create_success(monkeypatch, key="RHAI-90000"):
    created = {}

    def create_issue(**kwargs):
        created.update(kwargs)
        return {"key": key, "url": f"{JIRA_BASE}/browse/{key}"}

    monkeypatch.setattr(mod.jira_ops, "create_issue", create_issue)
    monkeypatch.setattr(
        mod.jira_ops,
        "get_issue",
        lambda issue_key, fields=None: {
            "key": issue_key,
            "labels": list(created.get("labels") or []),
            "priority": "Blocker",
            "security": mod.CONFORMA_JIRA_SECURITY_LEVEL,
            "components": [
                component.get("name") if isinstance(component, dict) else component
                for component in created.get("components", [])
            ],
            "description_adf": created.get("description"),
            "status": "Refinement",
            mod.TEAM_FIELD: {"id": mod.TEAM_ID},
        },
    )
    return created


DEFAULT_RESULT_FIELDS = {
    "status",
    "dry_run",
    "preview_id",
    "release",
    "environment",
    "discovered",
    "violations",
    "proposed_creations",
    "proposed_checklist_updates",
    "created",
    "skipped",
    "failed",
    "uncertain",
    "attempts",
}


def _two_group_violation(**overrides):
    violation = _violation(
        uncovered_components=["odh-ogx-core-v3-6", "odh-vllm-v3-6"],
        all_components=["odh-ogx-core-v3-6", "odh-vllm-v3-6"],
        jira_components=["AI-Guardrails", "AI Serving"],
    )
    violation.update(overrides)
    return violation


def _creation_labels(components, rule="rpm_signature.allowed:1234567890abcdef"):
    return [
        "conforma",
        "conforma-violation",
        *(mod.build_violation_label("rhoai-3.6", component, rule) for component in components),
    ]


def _patch_two_group_catalog(monkeypatch):
    mapping = {
        "odh-ogx-core": "AI-Guardrails",
        "odh-vllm": "AI Serving",
    }

    def resolve(names, catalog):
        return {name: mapping.get(mod.strip_version_suffix(name)) for name in names}

    monkeypatch.setattr(mod.component_catalog_ops, "resolve_jira_components", resolve)


def _creation_context():
    return {
        "run": {"id": "run-default-jira-creation"},
        "environment": "prod",
        "application": {"release": "rhoai-3.6"},
    }


def _run_preview(monkeypatch, tmp_path, *, tickets=(), violations, catalog=CATALOG):
    _patch_two_group_catalog(monkeypatch)
    monkeypatch.setattr(mod, "resolve_related_link_type", lambda: ("Relates to", None))
    context = _creation_context()
    run_dir = _patch_sync_env(
        monkeypatch,
        tmp_path,
        tickets=tickets,
        violations=violations,
        catalog=catalog,
        context=context,
    )
    updates = []

    def record_update(run_dir, step, status, **outputs):
        updates.append({"run_dir": run_dir, "step": step, "status": status, "outputs": outputs})
        return {}

    monkeypatch.setattr(mod.conforma_context_ops, "update_step", record_update)
    preview = mod.sync()
    pending_update = next(item for item in updates if item["status"] == "jira_creation_pending_confirmation")
    pending_context = deepcopy(context)
    pending_context.setdefault("steps", {})["jira_sync"] = {
        "status": pending_update["status"],
        **pending_update["outputs"],
    }
    pending_context["steps"]["jira_sync"].setdefault("preview", preview)
    pending_context["steps"]["jira_sync"].setdefault("preview_id", preview.get("preview_id"))
    monkeypatch.setattr(mod.conforma_context_ops, "load", lambda _run_dir: deepcopy(pending_context))
    return run_dir, preview, pending_context, updates


def _refresh_pending_preview_fingerprint(preview, context):
    """Keep a test's persisted preview identity aligned after changing its payload."""
    preview["preview_fingerprint"] = mod._preview_fingerprint(preview)
    context["steps"]["jira_sync"]["preview_fingerprint"] = preview["preview_fingerprint"]
    context["steps"]["jira_sync"]["preview"] = deepcopy(preview)


class TestChecklistUpdateHelpers:
    @pytest.mark.parametrize(
        "components,match",
        [("not-a-list", "list of strings"), ([""], "empty name")],
    )
    def test_prepare_checklist_update_rejects_malformed_jira_components(self, monkeypatch, components, match):
        description = mod.jira_checklist_ops.create_description("Existing", ["component"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "description_adf": description, "components": components},
        )

        with pytest.raises(mod.JiraCreationPreviewError, match=match):
            mod._prepare_checklist_update({"key": "RHAI-1"}, ["component"], "2026-10-15T10:11:12Z")

    def test_prepare_checklist_update_returns_description_plan(self, monkeypatch):
        original = mod.jira_checklist_ops.create_description("Existing", ["component-a"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "description_adf": original, "components": []},
        )
        update = mod._prepare_checklist_update(
            {"key": "RHAI-1", "summary": "Conforma violation", "url": "https://jira/RHAI-1"},
            ["component-a", "component-b"],
            "2026-10-15T10:11:12Z",
        )
        assert update["key"] == "RHAI-1"
        assert update["url"] == "https://jira/RHAI-1"
        assert update["original_description"] == original
        assert update["original_description_sha256"] == mod._json_digest(original)
        assert update["changed"] is True
        assert update["added"] == ["component-b"]

    @pytest.mark.parametrize(
        "ticket,response,match",
        [
            ({}, {"description_adf": None}, "has no key"),
            ({"key": "RHAI-1"}, None, "malformed response"),
            ({"key": "RHAI-1"}, {"key": "RHAI-1", "error": "denied"}, "Unable to read Jira description"),
            ({"key": "RHAI-1"}, {"key": "RHAI-1"}, "missing from the REST v3 response"),
            (
                {"key": "RHAI-1"},
                {"description_adf": mod.jira_checklist_ops.create_description("Existing", ["component"])},
                "component field",
            ),
            ({"key": "RHAI-1"}, {"description_adf": {"type": "paragraph"}, "components": []}, "is malformed"),
        ],
    )
    def test_prepare_checklist_update_fails_closed(self, monkeypatch, ticket, response, match):
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: response)
        with pytest.raises(mod.JiraCreationPreviewError, match=match):
            mod._prepare_checklist_update(ticket, ["component"], "2026-10-15T10:11:12Z")

    def test_prepare_checklist_update_reports_unchanged_state(self, monkeypatch):
        original = mod.jira_checklist_ops.create_description("Existing", ["component"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "description_adf": original, "components": []},
        )
        result = mod._prepare_checklist_update({"key": "RHAI-1"}, ["component"], "2026-10-15T10:11:12Z")
        assert result["changed"] is False

    def test_apply_one_checklist_update_updates_and_verifies_adf(self, monkeypatch):
        original = mod.jira_checklist_ops.create_description("Existing", ["component-a"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "description_adf": original, "components": []},
        )
        update = mod._prepare_checklist_update(
            {"key": "RHAI-1"}, ["component-a", "component-b"], "2026-10-15T10:11:12Z"
        )
        reads = iter(
            [
                {"key": "RHAI-1", "description_adf": original, "components": []},
                {"key": "RHAI-1", "description_adf": update["description"], "components": []},
            ]
        )
        calls = []
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: next(reads))
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, **fields: calls.append((key, fields)) or {"key": key, "updated": ["description"]},
        )
        result = mod._apply_one_checklist_update(update)
        assert result["status"] == "updated"
        assert result["key"] == "RHAI-1"
        assert "original_description" not in result
        assert calls == [("RHAI-1", {"description": update["description"], "component_additions": None})]

    def test_apply_one_checklist_update_adds_missing_component_without_replacing_unrelated(self, monkeypatch):
        original = mod.jira_checklist_ops.create_description("Existing", ["component"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "description_adf": original, "components": ["Unrelated"]},
        )
        update = mod._prepare_checklist_update(
            {"key": "RHAI-1"}, ["component"], "2026-10-15T10:11:12Z", ["AI-Guardrails"]
        )
        reads = iter(
            [
                {"key": "RHAI-1", "description_adf": original, "components": ["Unrelated"]},
                {
                    "key": "RHAI-1",
                    "description_adf": original,
                    "components": ["AI-Guardrails", "Unrelated"],
                },
            ]
        )
        calls = []
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: next(reads))
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, **fields: calls.append((key, fields)) or {"key": key, "updated": ["components"]},
        )

        result = mod._apply_one_checklist_update(update)

        assert result["components_added"] == ["AI-Guardrails"]
        assert calls == [("RHAI-1", {"description": None, "component_additions": ["AI-Guardrails"]})]

    def test_apply_one_checklist_update_refuses_stale_description(self, monkeypatch):
        original = mod.jira_checklist_ops.create_description("Existing", ["component"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "description_adf": original, "components": []},
        )
        update = mod._prepare_checklist_update({"key": "RHAI-1"}, ["component", "new"], "2026-10-15T10:11:12Z")
        calls = []
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda *args, **kwargs: {
                "description_adf": mod.jira_checklist_ops.create_description("Changed", ["component"]),
                "components": [],
            },
        )
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: calls.append(args))
        with pytest.raises(RuntimeError, match="changed after preview"):
            mod._apply_one_checklist_update(update)
        assert calls == []

    def test_apply_one_checklist_update_refuses_stale_components(self, monkeypatch):
        original = mod.jira_checklist_ops.create_description("Existing", ["component"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "description_adf": original, "components": ["Unrelated"]},
        )
        update = mod._prepare_checklist_update({"key": "RHAI-1"}, ["component"], "2026-10-15T10:11:12Z", ["Target"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda *args, **kwargs: {
                "key": "RHAI-1",
                "description_adf": original,
                "components": ["Different"],
            },
        )
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: pytest.fail("stale write"))

        with pytest.raises(RuntimeError, match="Jira components.*changed after preview"):
            mod._apply_one_checklist_update(update)

    def test_apply_one_checklist_update_verifies_without_writing_when_already_desired(self, monkeypatch):
        description = mod.jira_checklist_ops.create_description("Existing", ["component"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda *args, **kwargs: {"key": "RHAI-1", "description_adf": description, "components": []},
        )
        update = mod._prepare_checklist_update({"key": "RHAI-1"}, ["component"], "2026-10-15T10:11:12Z", [])
        reads = iter(
            [
                {"key": "RHAI-1", "description_adf": description, "components": []},
                {"key": "RHAI-1", "description_adf": description, "components": []},
            ]
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: next(reads))
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: pytest.fail("no-op write"))

        result = mod._apply_one_checklist_update(update)

        assert result["status"] == "updated"
        assert result["components_added"] == []

    def test_apply_one_checklist_update_rejects_malformed_current_read(self, monkeypatch):
        original = mod.jira_checklist_ops.create_description("Existing", ["component"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "description_adf": original, "components": []},
        )
        update = mod._prepare_checklist_update({"key": "RHAI-1"}, ["component", "new"], "2026-10-15T10:11:12Z")
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: None)
        with pytest.raises(RuntimeError, match="Unable to verify current Jira state.*malformed"):
            mod._apply_one_checklist_update(update)

    @pytest.mark.parametrize(
        "write_result,verify_result,match",
        [
            ({"error": "denied"}, None, "denied"),
            (None, None, "malformed response"),
            (
                {"updated": ["description"]},
                {"error": "read denied"},
                "Unable to verify Jira description and components",
            ),
            (
                {"updated": ["description"]},
                {
                    "description_adf": mod.jira_checklist_ops.create_description("Wrong", ["other-component"]),
                    "components": [],
                },
                "verification failed",
            ),
        ],
    )
    def test_apply_one_checklist_update_reports_failures(self, monkeypatch, write_result, verify_result, match):
        original = mod.jira_checklist_ops.create_description("Existing", ["component"])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "description_adf": original, "components": []},
        )
        update = mod._prepare_checklist_update({"key": "RHAI-1"}, ["component", "new"], "2026-10-15T10:11:12Z")
        reads = iter(
            [
                {"description_adf": update["original_description"], "components": []},
                verify_result or {"description_adf": update["description"], "components": []},
            ]
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda *args, **kwargs: next(reads))
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: write_result)
        with pytest.raises(RuntimeError, match=match):
            mod._apply_one_checklist_update(update)


def _patch_empty_reconciliation(monkeypatch):
    def empty(*args, **kwargs):
        return {"issues": [], "total": 0}

    monkeypatch.setattr(mod.jira_ops, "search_issues", empty)
    monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", empty)


class TestSync:
    @pytest.mark.parametrize(
        ("context_mode", "preview_mode", "action", "include_question", "expected_error"),
        [
            ("unsupported", "interactive", None, True, "unsupported execution mode"),
            ("unattended_all_writes", "interactive", None, True, "does not match the current execution mode"),
            ("unattended_all_writes", "unattended_all_writes", None, False, "continue action without a question"),
            (
                "unattended_all_writes",
                "unattended_all_writes",
                "continue",
                True,
                "continue action without a question",
            ),
            ("interactive", "interactive", "continue", False, "must not include an unattended action"),
        ],
    )
    def test_jira_preview_rejects_mode_inconsistent_question_state(
        self, monkeypatch, tmp_path, context_mode, preview_mode, action, include_question, expected_error
    ):
        run_dir, preview, context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation()],
        )
        context["execution_mode"] = context_mode
        preview["execution_mode"] = preview_mode
        preview.pop("unattended_action", None)
        if action is not None:
            preview["unattended_action"] = action
        if not include_question:
            preview.pop("user_question", None)
        _refresh_pending_preview_fingerprint(preview, context)

        with pytest.raises(mod.JiraCreationPreviewError, match=expected_error):
            mod.validate_jira_creation_preview(run_dir, context)

    def test_jira_preview_rejects_stale_context_fingerprint(self, monkeypatch, tmp_path):
        run_dir, _preview, context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation()],
        )
        context["steps"]["jira_sync"]["preview_fingerprint"] = "stale-preview-fingerprint"

        with pytest.raises(mod.JiraCreationPreviewError, match="fingerprint is stale"):
            mod.validate_jira_creation_preview(run_dir, context)

    def test_apply_rejects_a_preview_changed_after_validation(self, monkeypatch, tmp_path):
        run_dir, preview, context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation()],
        )
        altered_preview = deepcopy(preview)
        altered_preview["preview_fingerprint"] = "altered-preview-fingerprint"
        monkeypatch.setattr(mod, "validate_jira_creation_preview", lambda *args, **kwargs: preview)

        with pytest.raises(mod.JiraCreationPreviewError, match="changed before apply"):
            mod._apply_preview(run_dir, context, altered_preview)

    def test_apply_noop_preview_has_no_write_authorization(self, monkeypatch, tmp_path):
        run_dir, preview, context, updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[],
        )

        result = mod._apply_preview(run_dir, context, preview)

        assert result["created"] == []
        assert "write_authorization" not in result
        assert any(item["status"] == "jira_creation_completed" for item in updates)

    def test_apply_retains_previous_checklist_failure_for_noop_preview(self, monkeypatch, tmp_path):
        run_dir, preview, context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[],
        )
        context["steps"]["jira_sync"]["checklist_progress"] = [
            {"status": "failed", "result": {"key": "RHAI-1", "error": "prior update failed"}}
        ]

        result = mod._apply_preview(run_dir, context, preview)

        assert result["checklist_update_failures"] == [{"key": "RHAI-1", "error": "prior update failed"}]

    def test_stale_existing_checklist_is_marked_inactive_when_violation_disappears(self, monkeypatch, tmp_path):
        description = OPEN_TICKET["description"] + "\nConforma component checklist"
        ticket = {
            **OPEN_TICKET,
            "description": description,
            "description_adf": mod.jira_checklist_ops.create_description(
                OPEN_TICKET["description"], ["odh-ogx-core-v3-6"]
            ),
        }
        _patch_sync_env(monkeypatch, tmp_path, tickets=[ticket], violations=[])

        result = mod.sync()

        update = result["proposed_checklist_updates"][0]
        assert update["active_components"] == []
        assert update["marked_done"] == ["odh-ogx-core-v3-6"]
        assert result["proposed_creations"] == []

    def test_already_inactive_stale_checklist_is_unchanged_without_group_reference(self, monkeypatch, tmp_path):
        description = mod.jira_checklist_ops.create_description(OPEN_TICKET["description"], ["odh-ogx-core-v3-6"])
        inactive = mod.jira_checklist_ops.reconcile_description(description, [], "2026-10-15T10:11:12Z")["description"]
        ticket = {
            **OPEN_TICKET,
            "description": OPEN_TICKET["description"] + "\nConforma component checklist",
            "description_adf": inactive,
        }
        _patch_sync_env(monkeypatch, tmp_path, tickets=[ticket], violations=[])

        result = mod.sync()

        assert result["proposed_checklist_updates"] == []
        assert result["skipped"][0]["reason"] == "checklist_and_components_unchanged"

    def test_existing_checklist_with_no_changes_is_skipped(self, monkeypatch, tmp_path):
        description = mod.jira_checklist_ops.create_description(OPEN_TICKET["description"], ["odh-ogx-core-v3-6"])
        ticket = {**OPEN_TICKET, "description_adf": description}
        _patch_sync_env(monkeypatch, tmp_path, tickets=[ticket], violations=[_violation()])

        result = mod.sync()

        assert result["proposed_checklist_updates"] == []
        assert result["skipped"][0]["reason"] == "checklist_and_components_unchanged"
        assert result["violations"][0]["groups"][0]["status"] == "checklist_and_components_unchanged"

    def test_existing_checklist_proposes_component_only_addition(self, monkeypatch, tmp_path):
        description = mod.jira_checklist_ops.create_description(OPEN_TICKET["description"], ["odh-ogx-core-v3-6"])
        ticket = {**OPEN_TICKET, "components": [], "description_adf": description}
        _patch_sync_env(monkeypatch, tmp_path, tickets=[ticket], violations=[_violation()])
        monkeypatch.setattr(
            mod.component_catalog_ops,
            "resolve_jira_components",
            lambda names, catalog: {name: "AI-Guardrails" for name in names},
        )

        result = mod.sync()

        update = result["proposed_checklist_updates"][0]
        assert update["changed"] is False
        assert update["components_to_add"] == ["AI-Guardrails"]
        assert update["original_jira_components"] == []
        assert update["target_jira_components"] == ["AI-Guardrails"]

    def test_unchanged_stale_checklist_does_not_change_unrelated_violation_group(self, monkeypatch, tmp_path):
        stale_description = (
            "Conforma violation: old.rule\nRelease: rhoai-3.6\nEnvironment: prod\nKonflux components: old-component"
        )
        inactive_checklist = mod.jira_checklist_ops.reconcile_description(
            mod.jira_checklist_ops.create_description(stale_description, ["old-component"]),
            [],
            "2026-10-15T10:11:12Z",
        )["description"]
        stale_ticket = {
            **OPEN_TICKET,
            "key": "RHOAIENG-80002",
            "summary": "Conforma violation: old.rule in old-component",
            "description": (stale_description + "\n" + mod.jira_checklist_ops.CHECKLIST_HEADING),
            "description_adf": inactive_checklist,
            "labels": ["conforma", "conforma-violation", "conforma-rhoai-3-6-old-component"],
        }
        _patch_sync_env(
            monkeypatch,
            tmp_path,
            tickets=[OPEN_TICKET, stale_ticket],
            violations=[_violation()],
        )

        result = mod.sync()

        assert result["violations"][0]["groups"][0]["status"] == "checklist_update_proposed"
        assert any(item["reason"] == "checklist_and_components_unchanged" for item in result["skipped"])

    def test_existing_checklist_reappearance_is_in_confirmation_preview(self, monkeypatch, tmp_path):
        description = mod.jira_checklist_ops.create_description(OPEN_TICKET["description"], ["odh-ogx-core-v3-6"])
        inactive = mod.jira_checklist_ops.reconcile_description(description, [], "2026-10-15T10:11:12Z")["description"]
        ticket = {**OPEN_TICKET, "description_adf": inactive}
        _patch_sync_env(monkeypatch, tmp_path, tickets=[ticket], violations=[_violation()])

        result = mod.sync()

        assert result["proposed_checklist_updates"][0]["reappeared"] == ["odh-ogx-core-v3-6"]
        assert "Reopen checklist items: odh-ogx-core-v3-6" in result["user_question"]["question_text"]

    def test_existing_ticket_reference_without_key_is_reported(self, monkeypatch, tmp_path):
        _patch_sync_env(monkeypatch, tmp_path, tickets=[], violations=[_violation()])
        prepared = mod.prepare_violation_groups(_violation(), [], CATALOG, "rhoai-3.6")
        prepared["groups"][0]["existing"] = {"status": "Open"}
        monkeypatch.setattr(mod, "prepare_violation_groups", lambda *args, **kwargs: prepared)

        result = mod.sync()

        assert result["skipped"][0]["reason"] == "missing_existing_ticket_key"
        assert result["violations"][0]["groups"][0]["status"] == "failed"

    @pytest.mark.parametrize(
        "ticket,expected",
        [
            ({**OPEN_TICKET, "description": ""}, False),
            ({**OPEN_TICKET, "status": "Closed"}, False),
            ({**OPEN_TICKET, "labels": ["conforma"]}, False),
            ({**OPEN_TICKET, "labels": [*OPEN_TICKET["labels"], "conforma-exception-ai-skill"]}, False),
            ({**OPEN_TICKET, "labels": ["conforma", "conforma-violation", "conforma-rhoai-3-7-rule"]}, False),
        ],
    )
    def test_stale_checklist_candidate_exclusions(self, ticket, expected):
        assert mod._is_stale_checklist_ticket(ticket, "rhoai-3.6", "prod") is expected

    def test_stale_candidate_with_adf_description_and_current_violation_overlap(self):
        ticket = {
            **OPEN_TICKET,
            "description": mod.jira_checklist_ops.create_description(OPEN_TICKET["description"], ["odh-ogx-core-v3-6"]),
        }
        assert mod._is_stale_checklist_ticket(ticket, "rhoai-3.6", "prod") is True
        assert mod._ticket_has_active_violation(ticket, [_violation()]) is True
        assert mod._ticket_has_active_violation(ticket, [_violation(rule="other.rule")]) is False

    def test_creates_and_writes_jira_sync_json(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, updates = _run_preview(
            monkeypatch, tmp_path, tickets=[], violations=[_violation()]
        )
        _patch_empty_reconciliation(monkeypatch)
        _mock_create_success(monkeypatch)
        out = mod.sync(apply=True)
        assert out["dry_run"] is False
        assert out["release"] == "rhoai-3.6"
        assert out["environment"] == "prod"
        group = out["violations"][0]["groups"][0]
        assert group["created"]["key"] == "RHAI-90000"
        assert any(a.startswith("created RHAI-90000") for a in out["actions"])
        sync_file = tmp_path / "run" / "jira_sync.json"
        assert sync_file.is_file()
        written = json.loads(sync_file.read_text())
        assert written["violations"][0]["groups"][0]["created"]["key"] == "RHAI-90000"
        assert any(item["status"] == "jira_creation_completed" for item in updates)

    def test_dry_run_plans_no_writes(self, monkeypatch, tmp_path):
        _patch_sync_env(monkeypatch, tmp_path, tickets=[], violations=[_violation()])

        def no_write(*a, **k):
            raise AssertionError("dry run must not write")

        monkeypatch.setattr(mod.jira_ops, "create_issue", no_write)
        monkeypatch.setattr(mod.jira_ops, "update_issue", no_write)
        out = mod.sync()
        assert out["dry_run"] is True
        group = out["violations"][0]["groups"][0]
        assert group["status"] == "proposed"
        assert group["creation"]["summary"] == (
            "Conforma violation: rpm_signature.allowed:1234567890abcdef in odh-ogx-core-v3-6"
        )
        assert group["create_url"].startswith(f"{JIRA_BASE}/secure/CreateIssueDetails!init.jspa?")
        assert not (tmp_path / "run" / "jira_sync.json").exists()
        assert any(a.startswith("[dry-run] would create") for a in out["actions"])

    def test_existing_open_ticket_blocks_create(self, monkeypatch, tmp_path):
        _patch_sync_env(monkeypatch, tmp_path, tickets=[OPEN_TICKET], violations=[_violation()])

        def no_write(*a, **k):
            raise AssertionError("existing ticket must block creation")

        monkeypatch.setattr(mod.jira_ops, "create_issue", no_write)
        out = mod.sync()
        group = out["violations"][0]["groups"][0]
        assert group["existing"]["key"] == "RHOAIENG-80001"
        assert group["status"] == "checklist_update_proposed"
        assert "create_url" not in group
        assert out["proposed_creations"] == []
        assert out["proposed_checklist_updates"][0]["key"] == "RHOAIENG-80001"

    def test_existing_ticket_checklist_update_is_previewed_without_writing(self, monkeypatch, tmp_path):
        _patch_sync_env(monkeypatch, tmp_path, tickets=[OPEN_TICKET], violations=[_violation()])
        monkeypatch.setattr(
            mod.jira_ops, "update_issue", lambda *args, **kwargs: pytest.fail("existing ticket updated")
        )
        out = mod.sync()
        group = out["violations"][0]["groups"][0]
        assert group["status"] == "checklist_update_proposed"
        assert out["proposed_checklist_updates"][0]["changed"] is True

    def test_new_component_joins_existing_checklist_with_date_note(self, monkeypatch, tmp_path):
        active_components = ["odh-ogx-core-v3-6", "odh-vllm-v3-6"]
        ticket = {
            **OPEN_TICKET,
            "description_adf": mod.jira_checklist_ops.create_description(
                OPEN_TICKET["description"], ["odh-ogx-core-v3-6"]
            ),
        }
        _patch_sync_env(
            monkeypatch,
            tmp_path,
            tickets=[ticket],
            violations=[_violation(uncovered_components=active_components, all_components=active_components)],
        )
        monkeypatch.setattr(
            mod.component_catalog_ops,
            "resolve_jira_components",
            lambda names, catalog: {name: "AI-Guardrails" for name in names},
        )

        result = mod.sync()

        update = result["proposed_checklist_updates"][0]
        assert update["key"] == OPEN_TICKET["key"]
        assert update["added"] == ["odh-vllm-v3-6"]
        table_rows = update["description"]["content"][-1]["content"][1:]
        added_row = next(row for row in table_rows if mod.jira_checklist_ops._row_component(row) == "odh-vllm-v3-6")
        assert "added by AI skill on " in "".join(mod.jira_checklist_ops._text_values(added_row["content"][2]))

    def test_existing_ticket_checklist_preview_fails_closed_for_malformed_adf(self, monkeypatch, tmp_path):
        _patch_sync_env(monkeypatch, tmp_path, tickets=[OPEN_TICKET], violations=[_violation()])
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {
                "key": key,
                "description_adf": {"type": "paragraph", "content": []},
                "components": [],
            },
        )
        with pytest.raises(mod.JiraCreationPreviewError, match="is malformed"):
            mod.sync()

    def test_dry_run_with_existing_ticket_emits_no_create(self, monkeypatch, tmp_path):
        _patch_sync_env(monkeypatch, tmp_path, tickets=[OPEN_TICKET], violations=[_violation()])
        out = mod.sync()
        group = out["violations"][0]["groups"][0]
        assert group["existing"]["key"] == "RHOAIENG-80001"
        assert "created" not in group and "create_url" not in group
        assert out["proposed_checklist_updates"][0]["key"] == "RHOAIENG-80001"
        assert not any(a.startswith("created ") for a in out["actions"])

    def test_create_failure_recorded(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[], violations=[_violation()]
        )
        _patch_empty_reconciliation(monkeypatch)
        monkeypatch.setattr(mod.jira_ops, "create_issue", lambda **kw: {"key": None, "url": None, "error": "denied"})
        out = mod.sync(apply=True)
        assert out["failed"][0]["error"] == "denied"

    def test_prior_issue_linked_after_create(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[CLOSED_TICKET], violations=[_violation()]
        )
        _patch_empty_reconciliation(monkeypatch)
        _mock_create_success(monkeypatch)
        links = []
        monkeypatch.setattr(
            mod.jira_ops, "link_issues", lambda a, b, link_type=None: links.append((a, b)) or {"ok": True}
        )
        out = mod.sync(apply=True)
        assert any(a.startswith("created RHAI-90000") for a in out["actions"])
        assert links == []
        assert out["violations"][0]["groups"][0]["prior_issues"][0]["key"] == "RHOAIENG-70681"

    def test_fully_covered_violation_skipped(self, monkeypatch, tmp_path):
        _patch_sync_env(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation(uncovered_components=[], all_components=[])],
        )
        out = mod.sync()
        assert out["violations"][0]["status"] == "fully_covered"

    def test_empty_groups_appended(self, monkeypatch, tmp_path):
        _patch_sync_env(monkeypatch, tmp_path, tickets=[], violations=[_violation()])
        monkeypatch.setattr(mod, "group_components_by_jira", lambda uncovered, catalog: [])
        out = mod.sync()
        assert out["violations"][0]["groups"] == []

    def test_discovery_error_propagates(self, monkeypatch, tmp_path):
        _patch_sync_env(monkeypatch, tmp_path, tickets=[], violations=[_violation()])
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **k: (_ for _ in ()).throw(mod.jira_ops.JiraSearchError("bad", "jql")),
        )
        try:
            mod.sync()
            raise AssertionError("expected JiraSearchError")
        except mod.jira_ops.JiraSearchError:
            pass


class TestDefaultJiraCreationContract:
    def test_dry_run_has_stable_pending_result_and_all_violation_accounting(self, monkeypatch, tmp_path):
        fully_covered = _violation(
            rule="hermetic_task.hermetic",
            uncovered_components=[],
            all_components=["odh-ogx-core-v3-6"],
        )
        _patch_two_group_catalog(monkeypatch)
        _patch_sync_env(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_two_group_violation(), fully_covered],
        )
        updates = []
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "update_step",
            lambda run_dir, step, status, **outputs: (
                updates.append({"run_dir": run_dir, "step": step, "status": status, "outputs": outputs}) or {}
            ),
        )

        result = mod.sync()

        assert result["status"] == "jira_creation_pending_confirmation"
        assert DEFAULT_RESULT_FIELDS <= result.keys()
        assert result["dry_run"] is True
        assert result["created"] == []
        assert result["failed"] == []
        assert result["uncertain"] == []
        assert result["attempts"] == {}
        assert {item["rule"] for item in result["violations"]} == {
            "rpm_signature.allowed:1234567890abcdef",
            "hermetic_task.hermetic",
        }
        fully_covered_result = next(item for item in result["violations"] if item["rule"] == "hermetic_task.hermetic")
        assert fully_covered_result["status"] == "fully_covered"
        assert len(result["proposed_creations"]) == 2
        assert len({item["group_id"] for item in result["proposed_creations"]}) == 2
        proposal = result["proposed_creations"][0]
        assert proposal["project"] == "RHAI"
        assert proposal["issue_type"] == "Task"
        assert proposal["team_field"] == mod.TEAM_FIELD
        assert proposal["team"] == mod.TEAM_DISPLAY_NAME
        assert proposal["intended_status"] == "Refinement"
        assert proposal["jira_components"]
        pending = next(item for item in updates if item["status"] == "jira_creation_pending_confirmation")
        assert pending["step"] == "jira_sync"
        assert pending["outputs"]["preview"]["proposed_creations"] == result["proposed_creations"]
        assert pending["outputs"]["preview_id"] == result["preview_id"]

    def test_open_match_plans_checklist_update_per_group_and_closed_prior_remains_context(self, monkeypatch, tmp_path):
        _patch_two_group_catalog(monkeypatch)
        _patch_sync_env(
            monkeypatch,
            tmp_path,
            tickets=[OPEN_TICKET, CLOSED_TICKET],
            violations=[_two_group_violation()],
        )
        result = mod.sync()

        updates = result["proposed_checklist_updates"]
        assert len(updates) == 1
        assert updates[0]["key"] == OPEN_TICKET["key"]
        proposed = {item["jira_component"]: item for item in result["proposed_creations"]}
        assert "AI-Guardrails" not in proposed
        assert "AI Serving" in proposed
        guardrails_group = next(
            group for group in result["violations"][0]["groups"] if group["jira_component"] == "AI-Guardrails"
        )
        assert any(
            item["key"] == CLOSED_TICKET["key"]
            for group in result["violations"][0]["groups"]
            for item in group["prior_issues"]
        )
        assert guardrails_group["status"] == "checklist_update_proposed"

    def test_confirmed_sync_updates_existing_checklist_and_creates_new_ticket(self, monkeypatch, tmp_path):
        _patch_two_group_catalog(monkeypatch)
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[OPEN_TICKET, CLOSED_TICKET],
            violations=[_two_group_violation()],
        )
        _patch_empty_reconciliation(monkeypatch)
        for helper in ("self_heal_labels", "extend_partial_match", "link_ticket"):
            monkeypatch.setattr(
                mod,
                helper,
                lambda *args, _helper=helper, **kwargs: pytest.fail(f"default sync called {_helper}"),
            )
        create_calls = []
        update_calls = []

        def create_issue(**fields):
            create_calls.append(fields)
            return {"key": "RHAI-91001", "url": f"{JIRA_BASE}/browse/RHAI-91001"}

        monkeypatch.setattr(mod.jira_ops, "create_issue", create_issue)
        checklist_update = _preview["proposed_checklist_updates"][0]
        description_reads = iter(
            [
                {
                    "key": checklist_update["key"],
                    "description_adf": checklist_update["original_description"],
                    "components": checklist_update["original_jira_components"],
                },
                {
                    "key": checklist_update["key"],
                    "description_adf": checklist_update["description"],
                    "components": checklist_update["target_jira_components"],
                },
            ]
        )

        def update_issue(key, **fields):
            update_calls.append((key, fields))
            return {"key": key, "updated": ["description"]}

        def get_issue(key, fields=None):
            if fields and "description_adf" in fields and key == checklist_update["key"]:
                return next(description_reads)
            return {
                "key": key,
                "labels": _creation_labels(["odh-ogx-core-v3-6", "odh-vllm-v3-6"]),
                "priority": "Blocker",
                "security": mod.CONFORMA_JIRA_SECURITY_LEVEL,
                "components": ["AI Serving"],
                "description_adf": create_calls[-1]["description"],
                "status": "Refinement",
                mod.TEAM_FIELD: {"id": mod.TEAM_ID},
            }

        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            update_issue,
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", get_issue)

        result = mod.sync(apply=True)

        assert len(create_calls) == 1
        assert {"conforma", "conforma-violation"} <= set(create_calls[0]["labels"])
        assert isinstance(create_calls[0]["description"], dict)
        assert len(update_calls) == 1
        assert update_calls[0][0] == checklist_update["key"]
        assert result["updated_checklists"][0]["key"] == checklist_update["key"]
        assert result["status"] == "jira_creation_completed"
        assert result["created"][0]["key"] == "RHAI-91001"

    def test_confirmed_single_group_success_has_completed_status(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation()],
        )
        _patch_empty_reconciliation(monkeypatch)
        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            lambda **fields: {"key": "RHAI-91004", "url": f"{JIRA_BASE}/browse/RHAI-91004"},
        )
        created_description = {}

        def get_created_issue(key, fields=None):
            if fields and "description_adf" in fields:
                return {
                    "key": key,
                    "labels": _creation_labels(["odh-ogx-core-v3-6"]),
                    "priority": "Blocker",
                    "security": mod.CONFORMA_JIRA_SECURITY_LEVEL,
                    "components": ["AI-Guardrails"],
                    "description_adf": created_description["value"],
                    "status": "Refinement",
                    mod.TEAM_FIELD: {"id": mod.TEAM_ID},
                }
            return {"key": key}

        def create_issue(**fields):
            created_description["value"] = fields["description"]
            return {"key": "RHAI-91004", "url": f"{JIRA_BASE}/browse/RHAI-91004"}

        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            create_issue,
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", get_created_issue)

        result = mod.sync(apply=True)

        assert result["status"] == "jira_creation_completed"
        assert result["created"][0]["attempts"] == 1
        assert result["failed"] == []
        assert result["uncertain"] == []

    def test_missing_or_stale_preview_is_a_write_gate(self, monkeypatch, tmp_path):
        context = _creation_context()
        _patch_sync_env(monkeypatch, tmp_path, tickets=[], violations=[_violation()], context=context)
        monkeypatch.setattr(
            mod.jira_ops,
            "create_issue",
            lambda **kwargs: pytest.fail("creation attempted without a valid preview"),
        )
        with pytest.raises(RuntimeError, match="confirmation|preview"):
            mod.sync(apply=True)

        stale_root = tmp_path / "stale"
        stale_root.mkdir()
        run_dir, _preview, _pending_context, _updates = _run_preview(
            monkeypatch,
            stale_root,
            tickets=[],
            violations=[_violation()],
        )
        (run_dir / "coverage.json").write_text(json.dumps({"violations": [_violation(rule="changed.rule")]}))
        with pytest.raises(RuntimeError, match="stale|fingerprint|preview"):
            mod.sync(apply=True)

    def test_partial_and_failed_statuses_preserve_group_attempt_accounting(self, monkeypatch, tmp_path):
        _patch_two_group_catalog(monkeypatch)
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_two_group_violation()],
        )
        _patch_empty_reconciliation(monkeypatch)
        calls = []

        def create_issue(**fields):
            calls.append(fields)
            if len(calls) == 1:
                return {"key": None, "url": None, "error": "invalid component", "retryable": False}
            return {"key": "RHAI-91002", "url": f"{JIRA_BASE}/browse/RHAI-91002"}

        monkeypatch.setattr(mod.jira_ops, "create_issue", create_issue)
        created_descriptions = {}

        original_create_issue = create_issue

        def create_issue_with_description(**fields):
            result = original_create_issue(**fields)
            if result.get("key"):
                created_descriptions[result["key"]] = fields["description"]
            return result

        monkeypatch.setattr(mod.jira_ops, "create_issue", create_issue_with_description)
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {
                "key": key,
                "labels": _creation_labels(
                    ["odh-ogx-core-v3-6", "odh-vllm-v3-6"],
                ),
                "priority": "Blocker",
                "security": mod.CONFORMA_JIRA_SECURITY_LEVEL,
                "components": ["AI-Guardrails", "AI Serving"],
                "description_adf": created_descriptions.get(key),
                "status": "Refinement",
                mod.TEAM_FIELD: {"id": mod.TEAM_ID},
            },
        )
        result = mod.sync(apply=True)

        assert result["status"] == "jira_creation_partial_failure"
        assert len(result["failed"]) == 1
        assert result["failed"][0]["attempts"] == 1
        assert result["created"][0]["key"] == "RHAI-91002"
        assert result["attempts"][result["failed"][0]["group_id"]] == 1


class TestDefaultJiraCreationRetries:
    def test_retryable_failure_reconciles_before_exactly_three_attempts(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation()],
        )
        events = []

        def create_issue(**fields):
            events.append("create")
            return {
                "key": None,
                "url": None,
                "error": "gateway timeout",
                "retryable": True,
                "ambiguous": True,
            }

        def reconcile(*args, **kwargs):
            events.append("reconcile")
            return {"issues": [], "total": 0}

        monkeypatch.setattr(mod.jira_ops, "create_issue", create_issue)
        monkeypatch.setattr(mod.jira_ops, "search_issues", reconcile)
        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", reconcile)
        monkeypatch.setattr(mod, "sleep", lambda seconds: None, raising=False)

        result = mod.sync(apply=True)

        assert events.count("create") == 3
        assert events.count("reconcile") >= 2
        assert all(
            events.index("reconcile") < index for index, event in enumerate(events) if event == "create" and index > 0
        )
        assert result["status"] == "jira_creation_failed"
        assert result["failed"][0]["attempts"] == 3
        assert result["attempts"][result["failed"][0]["group_id"]] == 3

    def test_reconciliation_adopts_ticket_without_duplicate_create(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation()],
        )
        events = []

        def create_issue(**fields):
            events.append("create")
            return {
                "key": None,
                "url": None,
                "error": "request timed out after Jira accepted the request",
                "retryable": True,
                "ambiguous": True,
            }

        reconciliation_calls = []

        def reconcile(*args, **kwargs):
            events.append("reconcile")
            reconciliation_calls.append(len(reconciliation_calls))
            if len(reconciliation_calls) == 1:
                return {"issues": [], "total": 0}
            return {
                "issues": [
                    {
                        "key": "RHOAIENG-91003",
                        "summary": mod.build_ticket_summary(
                            "rpm_signature.allowed:1234567890abcdef", ["odh-ogx-core-v3-6"]
                        ),
                        "labels": _creation_labels(["odh-ogx-core-v3-6"]),
                        "url": f"{JIRA_BASE}/browse/RHOAIENG-91003",
                    }
                ],
                "total": 1,
            }

        monkeypatch.setattr(mod.jira_ops, "create_issue", create_issue)
        monkeypatch.setattr(mod.jira_ops, "search_issues", reconcile)
        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", reconcile)

        result = mod.sync(apply=True)

        assert events.count("create") == 1
        create_index = events.index("create")
        assert "reconcile" in events[create_index + 1 :]
        assert result["created"][0]["key"] == "RHOAIENG-91003"

    def test_authentication_or_permission_failure_stops_later_groups(self, monkeypatch, tmp_path):
        _patch_two_group_catalog(monkeypatch)
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_two_group_violation()],
        )
        _patch_empty_reconciliation(monkeypatch)
        calls = []

        def create_issue(**fields):
            calls.append(fields)
            return {
                "key": None,
                "url": None,
                "error": "403 Forbidden: permission denied",
                "retryable": False,
            }

        monkeypatch.setattr(mod.jira_ops, "create_issue", create_issue)

        with pytest.raises(RuntimeError, match="authentication|permission|403"):
            mod.sync(apply=True)

        assert len(calls) == 1

    def test_missing_jira_email_stops_later_groups(self, monkeypatch, tmp_path):
        _patch_two_group_catalog(monkeypatch)
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_two_group_violation()],
        )
        _patch_empty_reconciliation(monkeypatch)
        calls = []

        def create_issue(**fields):
            calls.append(fields)
            return {
                "key": None,
                "url": None,
                "error": "JIRA_EMAIL is not set. Add to ~/.conforma/.env: JIRA_EMAIL=you@redhat.com",
                "retryable": False,
            }

        monkeypatch.setattr(mod.jira_ops, "create_issue", create_issue)
        with pytest.raises(RuntimeError, match="JIRA_EMAIL"):
            mod.sync(apply=True)
        assert len(calls) == 1


class TestPreviewValidation:
    def test_rejects_invalid_context_shapes(self, tmp_path):
        with pytest.raises(mod.JiraCreationPreviewError, match="must be a mapping"):
            mod.validate_jira_creation_preview(tmp_path, None)
        with pytest.raises(mod.JiraCreationPreviewError, match="steps must be a mapping"):
            mod.validate_jira_creation_preview(tmp_path, {"steps": []})
        with pytest.raises(mod.JiraCreationPreviewError, match="jira_sync must be a mapping"):
            mod.validate_jira_creation_preview(tmp_path, {"steps": {"jira_sync": []}})

    def test_rejects_non_pending_status(self, tmp_path):
        with pytest.raises(mod.JiraCreationPreviewError, match="requires a current"):
            mod.validate_jira_creation_preview(tmp_path, {"steps": {"jira_sync": {"status": "completed"}}})

    def test_persisting_a_new_preview_clears_prior_creation_progress(self, monkeypatch, tmp_path):
        updates = []
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "update_step",
            lambda run_dir, step, status, **outputs: updates.append(
                {"run_dir": run_dir, "step": step, "status": status, "outputs": outputs}
            ),
        )
        preview = {
            "preview_metadata": {"preview_id": "preview-1"},
            "preview_fingerprint": "fingerprint-1",
            "proposed_creations": [{"group_id": "group-1"}],
            "skipped": [],
        }

        mod._persist_preview(tmp_path, preview)

        outputs = updates[0]["outputs"]
        assert outputs["progress"] == []
        assert outputs["attempts"] == {}
        assert outputs["uncertain"] == []

    def test_rejects_malformed_and_mismatched_preview_fingerprints(self, monkeypatch, tmp_path):
        run_dir, preview, pending_context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation()],
        )

        malformed = deepcopy(pending_context)
        malformed["steps"]["jira_sync"]["preview"] = None
        with pytest.raises(RuntimeError, match="missing or malformed"):
            mod._pending_preview(run_dir, malformed)

        wrong_run = deepcopy(pending_context)
        wrong_run["steps"]["jira_sync"]["preview"]["preview_metadata"]["run_id"] = "other-run"
        with pytest.raises(RuntimeError, match="different Conforma run"):
            mod._pending_preview(run_dir, wrong_run)

        bad_id = deepcopy(pending_context)
        bad_id["steps"]["jira_sync"]["preview"]["preview_id"] = "bad-preview-id"
        with pytest.raises(RuntimeError, match="fingerprint is invalid"):
            mod._pending_preview(run_dir, bad_id)

        bad_payload = deepcopy(pending_context)
        bad_payload["steps"]["jira_sync"]["preview"]["preview_fingerprint"] = "bad-payload-fingerprint"
        with pytest.raises(RuntimeError, match="payload fingerprint is invalid"):
            mod._pending_preview(run_dir, bad_payload)

        bad_environment = deepcopy(pending_context)
        bad_environment["environment"] = "stage"
        with pytest.raises(RuntimeError, match="release or environment"):
            mod._pending_preview(run_dir, bad_environment)

        assert preview["preview_fingerprint"]


class TestConformaTicketSecurityRepair:
    def test_preview_lists_current_and_target_assignment_security(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {
                "key": key,
                "url": f"{JIRA_BASE}/browse/{key}",
                "assignee": "Component Owner",
                "security": None,
            },
        )

        result = mod.repair_conforma_ticket_security(["RHOAIENG-97588"])

        assert result["status"] == "preview"
        assert result["tickets"] == [
            {
                "key": "RHOAIENG-97588",
                "url": f"{JIRA_BASE}/browse/RHOAIENG-97588",
                "current_assignee": "Component Owner",
                "current_security": None,
                "current_components": [],
                "target_assignee": None,
                "target_security": "Red Hat Employee",
                "target_components": [],
                "status": "planned",
                "components_to_add": [],
            }
        ]

    def test_apply_unassigns_and_sets_security_then_verifies(self, monkeypatch):
        calls = []
        states = iter(
            [
                {"key": "RHOAIENG-97588", "assignee": "Component Owner", "security": None},
                {"key": "RHOAIENG-97588", "assignee": None, "security": "Red Hat Employee"},
            ]
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: next(states))
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, **kwargs: calls.append((key, kwargs)) or {"key": key, "updated": ["assignee", "security"]},
        )

        result = mod.repair_conforma_ticket_security(["RHOAIENG-97588"], apply=True)

        assert result["status"] == "completed"
        assert result["tickets"][0]["status"] == "updated"
        assert calls == [
            (
                "RHOAIENG-97588",
                {
                    "components": [],
                    "extra_fields": {"assignee": None, "security": {"name": "Red Hat Employee"}},
                },
            )
        ]

    def test_repair_surfaces_read_failure(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"key": key, "error": "denied"})

        result = mod.repair_conforma_ticket_security(["RHOAIENG-97588"])

        assert result["status"] == "preview"
        assert result["failed"][0]["error"] == "denied"


class TestResumedProgress:
    def test_resumes_completed_checklist_update_without_repeating_write(self, monkeypatch, tmp_path):
        run_dir, preview, pending_context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[OPEN_TICKET], violations=[_violation()]
        )
        result = {"key": OPEN_TICKET["key"], "status": "updated"}
        pending_context["steps"]["jira_sync"]["checklist_progress"] = [
            {"key": OPEN_TICKET["key"], "status": "updated", "result": result}
        ]
        monkeypatch.setattr(mod.conforma_context_ops, "load", lambda _run_dir: deepcopy(pending_context))
        monkeypatch.setattr(
            mod,
            "_apply_one_checklist_update",
            lambda update: pytest.fail("completed checklist update was repeated"),
        )

        output = mod.sync(apply=True)

        assert preview["proposed_checklist_updates"]
        assert output["updated_checklists"] == [result]

    def test_resumes_failed_checklist_update_by_retrying_write(self, monkeypatch, tmp_path):
        _run_dir, _preview, pending_context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[OPEN_TICKET], violations=[_violation()]
        )
        failure = {"key": OPEN_TICKET["key"], "status": "failed", "error": "write failed"}
        pending_context["steps"]["jira_sync"]["checklist_progress"] = [
            {"key": OPEN_TICKET["key"], "status": "failed", "result": failure}
        ]
        monkeypatch.setattr(mod.conforma_context_ops, "load", lambda _run_dir: deepcopy(pending_context))
        retried = []
        monkeypatch.setattr(
            mod,
            "_apply_one_checklist_update",
            lambda update: retried.append(update["key"]) or {"key": update["key"], "status": "updated"},
        )

        output = mod.sync(apply=True)

        assert retried == [OPEN_TICKET["key"]]
        assert output["updated_checklists"] == [{"key": OPEN_TICKET["key"], "status": "updated"}]
        assert output["checklist_update_failures"] == []
        assert output["status"] == "jira_creation_completed"

    def test_checklist_update_failure_is_reported(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[OPEN_TICKET], violations=[_violation()]
        )
        monkeypatch.setattr(
            mod,
            "_apply_one_checklist_update",
            lambda update: (_ for _ in ()).throw(RuntimeError("write failed")),
        )

        output = mod.sync(apply=True)

        assert output["status"] == mod.FAILED_STATUS
        assert output["checklist_update_failures"][0]["error"] == "write failed"

    def test_checklist_authentication_failure_stops_and_persists(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[OPEN_TICKET], violations=[_violation()]
        )
        monkeypatch.setattr(
            mod,
            "_apply_one_checklist_update",
            lambda update: (_ for _ in ()).throw(RuntimeError("403 permission denied")),
        )
        persisted = []
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "update_step",
            lambda run_dir, step, status, **fields: persisted.append(status) or {},
        )

        with pytest.raises(RuntimeError, match="Jira authentication or permission failure"):
            mod.sync(apply=True)
        assert mod.FAILED_STATUS in persisted

    def test_resumes_prior_progress_and_skips_completed_group(self, monkeypatch, tmp_path):
        _run_dir, preview, pending_context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_two_group_violation()],
        )
        proposed = preview["proposed_creations"]
        pending_context["steps"]["jira_sync"]["status"] = mod.IN_PROGRESS_STATUS
        pending_context["steps"]["jira_sync"]["progress"] = [
            {
                "group_id": proposed[0]["group_id"],
                "status": "created",
                "attempts": 1,
                "result": {"key": "RESUMED-1", "group_id": proposed[0]["group_id"]},
            },
            {
                "group_id": "old-failed",
                "status": "failed",
                "attempts": 2,
                "result": {"group_id": "old-failed", "error": "old failure"},
            },
            {
                "group_id": "old-uncertain",
                "status": "uncertain",
                "attempts": 1,
                "result": {"group_id": "old-uncertain", "error": "old uncertainty"},
            },
            {
                "group_id": "old-skipped",
                "status": "skipped",
                "attempts": 0,
                "result": {"group_id": "old-skipped"},
            },
        ]
        monkeypatch.setattr(mod.conforma_context_ops, "load", lambda _run_dir: deepcopy(pending_context))
        calls = []

        def create_remaining(*args, **kwargs):
            calls.append(args[1])
            return {"status": "created", "attempts": 1, "created": {"key": "NEW-1"}}

        monkeypatch.setattr(mod, "create_violation_ticket_with_retries", create_remaining)
        result = mod.sync(apply=True)

        assert calls == [proposed[1]["konflux_components"]]
        assert {item["key"] for item in result["created"]} == {"RESUMED-1", "NEW-1"}
        assert result["failed"][0]["group_id"] == "old-failed"
        assert result["uncertain"][0]["group_id"] == "old-uncertain"
        assert result["attempts"][proposed[0]["group_id"]] == 1

    def test_records_uncertain_creation_with_created_reference(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation()],
        )
        monkeypatch.setattr(
            mod,
            "create_violation_ticket_with_retries",
            lambda *args, **kwargs: {
                "status": "uncertain",
                "attempts": 1,
                "error": "verification failed",
                "created": {"key": "UNCERTAIN-1"},
            },
        )
        result = mod.sync(apply=True)
        assert result["uncertain"] == [
            {
                "group_id": result["uncertain"][0]["group_id"],
                "reason": "creation_uncertain",
                "error": "verification failed",
                "ticket": {"key": "UNCERTAIN-1"},
            }
        ]
        assert result["violations"][0]["groups"][0]["status"] == "uncertain"

    def test_records_uncertain_creation_without_created_reference(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch,
            tmp_path,
            tickets=[],
            violations=[_violation()],
        )
        monkeypatch.setattr(
            mod,
            "create_violation_ticket_with_retries",
            lambda *args, **kwargs: {"status": "uncertain", "attempts": 1, "error": "ambiguous result"},
        )
        result = mod.sync(apply=True)
        assert result["uncertain"][0]["error"] == "ambiguous result"
        assert "ticket" not in result["uncertain"][0]


class TestPrivateHelpers:
    def test_mark_preview_group_handles_empty_and_later_group(self):
        assert mod._mark_preview_group({"violations": []}, "missing", "failed", {}) is None
        output = {
            "violations": [
                {"groups": [{"group_id": "other"}]},
                {"groups": [{"group_id": "target"}]},
            ]
        }
        assert mod._mark_preview_group(output, "target", "failed", {"error": "denied"}) is None
        assert output["violations"][1]["groups"][0]["status"] == "failed"

    def test_release_from_context_variants(self):
        assert mod._release_from_context({"application": {"release": "r1"}}) == "r1"
        assert mod._release_from_context({"application": {"version": "v1"}}) == "v1"
        assert mod._release_from_context({"user_query": "q1"}) == "q1"
        assert mod._release_from_context({}) == ""

    def test_load_coverage_violations_missing_file(self, tmp_path):
        try:
            mod._load_coverage_violations(tmp_path)
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "coverage.json not found" in str(exc)

    def test_load_catalog_failure_returns_empty(self, monkeypatch):
        monkeypatch.setattr(
            mod.component_catalog_ops,
            "load_catalog",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no clone")),
        )
        assert mod._load_catalog() == []

    def test_ticket_ref_with_and_without_analyzed_release(self):
        ref = mod._ticket_ref(
            {
                "key": "K",
                "status": "Open",
                "url": "u",
                "_analyzed_release": "rhoai-3.6",
                "fix_versions": ["RHOAI 3.6"],
            }
        )
        assert ref["release_relevance"] == "targets_current"
        assert mod._ticket_ref({"key": "K"})["release_relevance"] == "unknown"

    def test_jira_component_for_group(self):
        assert mod._jira_component_for_group({"jira_component": "J"}) == "J"
        assert mod._jira_component_for_group({"jira_component": "Unmapped"}) is None
        assert mod._jira_component_for_group({"jira_component": None}) is None

    def test_map_jira_components_dedupes(self):
        groups = [
            {"jira_component": "J"},
            {"jira_component": "J"},
            {"jira_component": "Unmapped"},
            {"jira_component": "K"},
        ]
        assert mod._map_jira_components(groups) == ["J", "K"]

    def test_existing_component_names(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"components": ["A", "B"]})
        assert mod._existing_component_names("K") == ["A", "B"]
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: {"error": "x"})
        assert mod._existing_component_names("K") == []

    def test_now_iso_format(self):
        import re

        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00", mod._now_iso())

    def test_compact_summary_with_values(self):
        out = {
            "discovered": [{"key": "A"}, {"key": "B"}],
            "status": "jira_creation_partial_failure",
            "proposed_creations": [{"summary": "would create"}],
            "proposed_checklist_updates": [{"key": "RHAI-1", "active_components": ["component"]}],
            "created": [{"key": "RHOAIENG-1"}, {"key": "RHOAIENG-2"}],
            "skipped": [{"reason": "existing_open_ticket"}],
            "failed": [{"error": "denied"}],
            "uncertain": [],
        }
        text = mod.compact_summary(out)
        assert "Discovered: 2 tickets" in text
        assert "Created: 2 (RHOAIENG-1, RHOAIENG-2)" in text
        assert "Proposed: 2" in text
        preview_text = mod.compact_summary({**out, "status": mod.DRY_RUN_STATUS})
        assert "Proposed component checklist updates" in preview_text
        assert "Skipped: 1" in text
        assert "Failed: 1" in text

    def test_compact_summary_empty(self):
        text = mod.compact_summary({"actions": [], "violations": []})
        assert "Discovered: 0 tickets" in text
        assert "Created: 0" in text
        assert "Uncertain: 0" in text


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
class TestCmdFind:
    def test_prints_table_no_writes(self, monkeypatch, capsys):
        monkeypatch.setattr(mod, "discover_conforma_tickets", lambda **k: [dict(OPEN_TICKET), dict(CLOSED_TICKET)])

        def no_write(tickets):
            raise AssertionError("find must not self-heal (read-only)")

        monkeypatch.setattr(mod, "self_heal_labels", no_write)
        assert mod.cmd_find() == 0
        out = capsys.readouterr().out
        assert "Discovered 2 conforma tickets:" in out
        assert "RHOAIENG-80001  [existing]  In Progress" in out
        assert "RHOAIENG-70681  [prior-issue]  Closed" in out
        assert "labeled" not in out

    def test_find_is_read_only_even_for_unlabeled_tickets(self, monkeypatch, capsys):
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **k: [{"key": "K-1", "labels": [], "summary": "Conforma violation: r in a"}],
        )

        def no_write(tickets):
            raise AssertionError("find must not self-heal (read-only)")

        monkeypatch.setattr(mod, "self_heal_labels", no_write)
        assert mod.cmd_find() == 0
        assert "Discovered 1" in capsys.readouterr().out


class TestCmdLabel:
    def test_prints_json_and_passes_apply_flag(self, monkeypatch, capsys):
        captured = {}
        monkeypatch.setattr(
            mod,
            "label_conforma_tickets",
            lambda apply=False: captured.update(apply=apply) or {"apply": apply, "actions": [], "status": "completed"},
        )

        assert mod.cmd_label(apply=True) == 0
        assert captured == {"apply": True}
        assert '"apply": true' in capsys.readouterr().out

    def test_write_failure_returns_nonzero(self, monkeypatch, capsys):
        monkeypatch.setattr(
            mod,
            "label_conforma_tickets",
            lambda apply=False: {"apply": apply, "actions": [], "status": "failed"},
        )

        assert mod.cmd_label(apply=True) == 1
        assert '"status": "failed"' in capsys.readouterr().out


class TestCmdAudit:
    def test_reports_gaps(self, monkeypatch, capsys):
        monkeypatch.setattr(mod, "discover_conforma_tickets", lambda **k: [dict(OPEN_TICKET)])
        monkeypatch.setattr(mod, "self_heal_labels", lambda tickets: ["labeled RHOAIENG-80001 +conforma"])
        assert mod.cmd_audit() == 0
        out = capsys.readouterr().out
        assert "labeled RHOAIENG-80001 +conforma" in out
        assert "Audited 1 tickets" in out
        assert "with gaps:" in out

    def test_prints_gap_details(self, monkeypatch, capsys):
        ticket = {**OPEN_TICKET, "labels": ["conforma"]}
        monkeypatch.setattr(mod, "discover_conforma_tickets", lambda **k: [ticket])
        monkeypatch.setattr(mod, "self_heal_labels", lambda tickets: [])
        assert mod.cmd_audit() == 0
        assert "RHOAIENG-80001: missing=" in capsys.readouterr().out


class TestCmdAuditTicket:
    def test_prints_single_ticket_evidence(self, monkeypatch, capsys):
        monkeypatch.setattr(
            mod,
            "audit_ticket_evidence",
            lambda key, violation, release: {
                "key": key,
                "status": "audited",
                "evidence": {"classification": "possible"},
            },
        )
        assert mod.cmd_audit_ticket("K-1", "rule", "component-v3-6", "rhoai-3.6") == 0
        assert '"status": "audited"' in capsys.readouterr().out


class TestModuleEntryPoint:
    def test_script_entry_point_runs_help(self, monkeypatch, capsys):
        script_path = str(Path(mod.__file__).resolve())
        scripts_dir = str(Path(script_path).parent)
        analyze_scripts_dir = str(Path(script_path).parents[1] / "skills" / "conforma-analyze" / "scripts")
        original_path = list(sys.path)
        original_argv = list(sys.argv)
        sys.path[:] = [item for item in sys.path if item not in {scripts_dir, analyze_scripts_dir}]
        sys.argv[:] = [script_path, "--help"]
        try:
            with pytest.raises(SystemExit) as exc_info:
                runpy.run_path(script_path, run_name="__main__")
            assert exc_info.value.code == 0
        finally:
            sys.path[:] = original_path
            sys.argv[:] = original_argv
        assert "usage:" in capsys.readouterr().out


class TestCmdRepair:
    def test_prints_actions(self, monkeypatch, tmp_path, capsys):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        monkeypatch.setattr(mod, "discover_conforma_tickets", lambda **k: [dict(OPEN_TICKET)])
        monkeypatch.setattr(mod, "_load_catalog", lambda: CATALOG)
        monkeypatch.setattr(mod.conforma_context_ops, "discover_run_dir", lambda explicit=None: run_dir)
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "load",
            lambda run_dir: {"application": {"release": "rhoai-3.6"}},
        )
        monkeypatch.setattr(mod, "repair_index", lambda tickets, release, catalog: ["repaired K: x"])
        assert mod.cmd_repair() == 0
        assert "repaired K: x" in capsys.readouterr().out


class TestCmdPrefillUrl:
    def test_prints_prefill_url(self, monkeypatch, capsys):
        monkeypatch.setattr(mod, "_load_catalog", lambda: CATALOG)
        monkeypatch.setattr(mod, "resolve_target_version", lambda release: release)
        monkeypatch.setattr(mod, "_load_semantic_detail_lookup", lambda run_dir: ({}, {}, "digest"))
        monkeypatch.setattr(mod.conforma_context_ops, "discover_run_dir", lambda explicit=None: Path("/tmp/run"))
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "load",
            lambda run_dir: {"environment": "stage", "application": {"release": "rhoai-3.6"}},
        )
        monkeypatch.setattr(
            mod.component_catalog_ops,
            "resolve_jira_components",
            lambda names, catalog: {n: "AI-Guardrails" for n in names},
        )
        assert mod.cmd_prefill_url("hermetic_task.hermetic", " odh-ogx-core , odh-vllm ", "10350") == 0
        url = capsys.readouterr().out.strip()
        assert url.startswith(f"{JIRA_BASE}/secure/CreateIssueDetails!init.jspa?")
        assert "pid=10350" in url
        assert "customfield_10855=rhoai-3.6" in url
        assert "components=AI-Guardrails%2CAI+Serving" in url or "components=" in url


class TestMain:
    def _set_argv(self, monkeypatch, *argv):
        monkeypatch.setattr("sys.argv", ["conforma_jira_ticket_ops.py", *argv])

    def test_sync_dry_run_prints_json_and_summary(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "create-jiras-for-conforma-violations")
        monkeypatch.setattr(mod, "sync", lambda apply=False: {"actions": [], "violations": [], "dry_run": not apply})
        assert mod.main() == 0
        out = capsys.readouterr().out
        assert '"dry_run": true' in out
        assert "## Jira sync summary" in out

    def test_sync_output_lists_all_proposed_tickets_before_confirmation(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "create-jiras-for-conforma-violations")
        proposals = [
            {
                "group_id": "g1",
                "summary": "Conforma violation: rule-a in component-a",
                "jira_component": "AI-Guardrails",
                "konflux_components": ["component-a"],
                "labels": ["conforma", "conforma-violation", "label-a"],
                "create_url": f"{JIRA_BASE}/secure/CreateIssueDetails!init.jspa?g=1",
            },
            {
                "group_id": "g2",
                "summary": "Conforma violation: rule-b in component-b",
                "jira_component": "AI Serving",
                "konflux_components": ["component-b"],
                "labels": ["conforma", "conforma-violation", "label-b"],
                "create_url": f"{JIRA_BASE}/secure/CreateIssueDetails!init.jspa?g=2",
            },
        ]
        question = "Create these 2 Jira ticket(s) with the labels shown below?\n" + "\n".join(
            line for proposal in proposals for line in mod._proposal_display_lines(proposal)
        )
        monkeypatch.setattr(
            mod,
            "sync",
            lambda apply=False: {
                "status": "jira_creation_pending_confirmation",
                "dry_run": not apply,
                "actions": [],
                "violations": [],
                "proposed_creations": proposals,
                "user_question": {"question_text": question, "question_options": ["Yes", "No"]},
            },
        )

        assert mod.main() == 0
        output = capsys.readouterr().out
        question_index = output.index(question)
        for proposal in proposals:
            assert output.index(proposal["summary"]) < question_index
            assert output.index(proposal["jira_component"]) < question_index
            assert output.index(proposal["create_url"]) < question_index
            for label in proposal["labels"]:
                assert output.index(label) < question_index

    def test_find_dispatch(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "find")
        monkeypatch.setattr(mod, "cmd_find", lambda: 0)
        assert mod.main() == 0

    def test_audit_ticket_dispatch(self, monkeypatch):
        self._set_argv(
            monkeypatch,
            "audit-ticket",
            "--key",
            "K-1",
            "--rule",
            "rule",
            "--components",
            "component-v3-6",
            "--release",
            "rhoai-3.6",
        )
        monkeypatch.setattr(mod, "cmd_audit_ticket", lambda key, rule, components, release: 0)
        assert mod.main() == 0

    def test_label_dispatch(self, monkeypatch):
        self._set_argv(monkeypatch, "label-conforma-tickets", "--apply")
        monkeypatch.setattr(mod, "cmd_label", lambda apply=False: 0 if apply else 1)
        assert mod.main() == 0

    def test_audit_dispatch(self, monkeypatch):
        self._set_argv(monkeypatch, "audit")
        monkeypatch.setattr(mod, "cmd_audit", lambda: 0)
        assert mod.main() == 0

    def test_repair_dispatch(self, monkeypatch):
        self._set_argv(monkeypatch, "repair")
        monkeypatch.setattr(mod, "cmd_repair", lambda: 0)
        assert mod.main() == 0

    def test_target_version_repair_dispatch(self, monkeypatch):
        self._set_argv(monkeypatch, "repair-target-versions", "--updates", "RHAI-1=3.6 GA RHOAI RELEASE")
        monkeypatch.setattr(mod, "cmd_repair_target_versions", lambda updates: 0)
        assert mod.main() == 0

    def test_prefill_url_dispatch(self, monkeypatch):
        self._set_argv(monkeypatch, "prefill-url", "--rule", "r", "--components", "a", "--project-id", "1")
        monkeypatch.setattr(mod, "cmd_prefill_url", lambda rule, components, project_id: 0)
        assert mod.main() == 0

    def test_search_error_returns_1_with_json(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "create-jiras-for-conforma-violations")
        monkeypatch.setattr(
            mod,
            "sync",
            lambda apply=False: (_ for _ in ()).throw(mod.jira_ops.JiraSearchError("bad jql", "jql", 400)),
        )
        assert mod.main() == 1
        err = capsys.readouterr().err
        payload = json.loads(err)
        assert payload["error"] == "bad jql"
        assert payload["jql"] == "jql"
        assert payload["status"] == 400

    def test_runtime_error_returns_1(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "audit")
        monkeypatch.setattr(mod, "cmd_audit", lambda: (_ for _ in ()).throw(RuntimeError("no active run")))
        assert mod.main() == 1
        assert "ERROR: no active run" in capsys.readouterr().err

    def test_summary_error_returns_structured_json(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "create-jiras-for-conforma-violations")
        monkeypatch.setattr(
            mod,
            "sync",
            lambda apply=False: (_ for _ in ()).throw(mod.JiraSummaryError("summary cannot fit")),
        )
        assert mod.main() == 1
        assert json.loads(capsys.readouterr().err) == {
            "error": "jira_summary_invalid",
            "message": "summary cannot fit",
        }


class TestRemainingCoveragePaths:
    def test_components_overlap_matches_nested_component_stem(self, monkeypatch):
        ticket = {"summary": "", "description": "", "components": []}
        monkeypatch.setattr(mod.conforma_jira_ops, "_extract_component_stems", lambda *_: ["component-v3-6-extra"])
        assert mod.components_overlap(ticket, ["component-v3-6"], []) is True

    def test_match_records_related_nonmanaged_ticket(self):
        violation = _violation(
            rule="test.no_failed_tests",
            uncovered_components=["rhoai-fbc-fragment-v3-6-ea-2"],
            semantic_details=["fbc-target-index-pruning-check"],
        )
        ticket = {
            "key": "RHOAIENG-97592",
            "summary": "Conforma violation: test.no_failed_tests in rhoai-fbc-fragment-v3-6-ea-2",
            "description": "Conforma violation: test.no_failed_tests\nRelease: rhoai-3.6-ea.2\nKonflux components:",
            "labels": [
                "conforma",
                "conforma-violation",
                "conforma-rhoai-3-6-ea-2-rhoai-fbc-fragment-test-no-failed-tests",
            ],
            "components": ["DevOps"],
            "status": "In Progress",
            "target_versions": ["RHOAI 3.6"],
        }
        result = mod.match_violation_to_tickets(violation, [ticket], analyzed_release="rhoai-3.6-ea.2")
        assert result["existing"]["key"] == "RHOAIENG-97592"
        assert "related_issues" not in result

    def test_resolve_target_version_fails_when_no_numeric_versions(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops, "get_client", lambda: type("Client", (), {"project_versions": lambda *_: []})()
        )
        with pytest.raises(RuntimeError, match="no numeric Target Version"):
            mod.resolve_target_version("rhoai-3.6-ea.2")

    def test_resolve_target_version_fails_when_product_match_is_ambiguous(self, monkeypatch):
        versions = [
            type("Version", (), {"name": name})() for name in ("3.6 EA2 RHOAI RELEASE", "3.6 ea2 rhoai release")
        ]
        monkeypatch.setattr(
            mod.jira_ops, "get_client", lambda: type("Client", (), {"project_versions": lambda *_: versions})()
        )
        with pytest.raises(RuntimeError, match="Multiple Jira Target Version values exactly match"):
            mod.resolve_target_version("rhoai-3.6-ea.2")

    def test_resolve_target_version_rejects_noncanonical_fuzzy_candidates(self, monkeypatch):
        versions = [type("Version", (), {"name": name})() for name in ("3.6 EA2 RHOAI HOTFIX", "3.6 EA2 RH0AI RELEASE")]
        monkeypatch.setattr(
            mod.jira_ops, "get_client", lambda: type("Client", (), {"project_versions": lambda *_: versions})()
        )
        with pytest.raises(RuntimeError, match="No Jira Target Version value matches"):
            mod.resolve_target_version("rhoai-3.6-ea.2")

    def test_resolve_target_version_does_not_select_other_ea_release(self, monkeypatch):
        versions = [type("Version", (), {"name": name})() for name in ("3.6 EA1 RHOAI RELEASE", "4.0 GA RHOAI")]
        monkeypatch.setattr(
            mod.jira_ops, "get_client", lambda: type("Client", (), {"project_versions": lambda *_: versions})()
        )
        with pytest.raises(RuntimeError, match="No Jira Target Version value matches"):
            mod.resolve_target_version("rhoai-3.6-ea.2")

    def test_create_builders_cover_target_without_components(self):
        fields = mod.build_create_fields("r.x", ["a"], [], "3.6 EA2", "desc")
        assert fields[mod.TARGET_VERSION_FIELD] == [{"name": "3.6 EA2"}]
        url = mod.build_prefill_url("10350", "r.x", ["a"], [], "3.6 EA2", "desc")
        assert "customfield_10855=3.6+EA2" in url

    def test_create_builders_cover_empty_normalized_components_with_target(self, monkeypatch):
        monkeypatch.setattr(mod.conforma_jira_ops, "normalize_conforma_components", lambda *args: [])
        fields = mod.build_create_fields("r.x", ["a"], ["unknown"], "3.6 EA2", "desc")
        assert "components" not in fields
        assert fields[mod.TARGET_VERSION_FIELD] == [{"name": "3.6 EA2"}]
        url = mod.build_prefill_url("10350", "r.x", ["a"], ["unknown"], "3.6 EA2", "desc")
        assert "components" not in url
        assert "customfield_10855=3.6+EA2" in url

    def test_proposal_display_lines_cover_missing_url_and_related_issue(self):
        lines = mod._proposal_display_lines(
            {
                "summary": "summary",
                "jira_component": None,
                "konflux_components": [],
                "labels": [],
                "related_issues": [{"key": "RHOAIENG-1"}],
            }
        )
        assert "Create URL" not in "\n".join(lines)
        assert "RHOAIENG-1" in "\n".join(lines)

    def test_apply_links_related_issue(self, monkeypatch, tmp_path):
        _run_dir, preview, pending_context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[], violations=[_violation()]
        )
        proposed = preview["proposed_creations"][0]
        proposed["related_issues"] = [{}, {"key": "RHOAIENG-1"}]
        _refresh_pending_preview_fingerprint(preview, pending_context)
        monkeypatch.setattr(
            mod,
            "create_violation_ticket_with_retries",
            lambda *args, **kwargs: {
                "status": "created",
                "attempts": 1,
                "created": {"key": "RHOAIENG-90000", "url": f"{JIRA_BASE}/browse/RHOAIENG-90000"},
            },
        )
        monkeypatch.setattr(mod.jira_ops, "link_issues", lambda *args, **kwargs: {"linked": True})
        monkeypatch.setattr(mod, "resolve_related_link_type", lambda: ("Relates to", None))
        result = mod._apply_preview(_run_dir, pending_context, preview)
        assert result["created"][0]["related_links"] == [
            {"key": "RHOAIENG-1", "status": "linked", "link_type": "Relates to"}
        ]

    def test_apply_records_link_warning_without_failing_creation(self, monkeypatch, tmp_path):
        run_dir, preview, pending_context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[], violations=[_violation()]
        )
        preview["proposed_creations"][0]["related_issues"] = [{"key": "RHOAIENG-1"}]
        _refresh_pending_preview_fingerprint(preview, pending_context)
        monkeypatch.setattr(mod, "resolve_related_link_type", lambda: (None, "unsupported link type"))
        monkeypatch.setattr(
            mod,
            "create_violation_ticket_with_retries",
            lambda *args, **kwargs: {
                "status": "created",
                "attempts": 1,
                "created": {"key": "RHOAIENG-90000", "url": f"{JIRA_BASE}/browse/RHOAIENG-90000"},
            },
        )
        result = mod._apply_preview(run_dir, pending_context, preview)
        assert result["status"] == mod.LINK_WARNING_STATUS
        assert result["related_link_warnings"] == ["unsupported link type"]
        assert result["created"][0]["related_links"][0]["status"] == "warning"

    def test_proposal_labels_fallback_and_security_repair_errors(self, monkeypatch):
        assert mod._proposal_labels({"unique_labels": ["canonical"]}) == [
            "conforma",
            "conforma-violation",
            "canonical",
        ]

        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "assignee": "owner", "security": None},
        )
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: {"error": "update denied"})
        failed_update = mod.repair_conforma_ticket_security(["K-1"], apply=True)
        assert failed_update["failed"][0]["error"] == "update denied"

        states = iter(
            [
                {"key": "K-2", "assignee": "owner", "security": None},
                {"key": "K-2", "assignee": "owner", "security": None},
            ]
        )
        monkeypatch.setattr(mod.jira_ops, "get_issue", lambda key, fields=None: next(states))
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: {"updated": True})
        failed_verification = mod.repair_conforma_ticket_security(["K-2"], apply=True)
        assert failed_verification["failed"][0]["status"] == "failed"

    def test_print_security_preview_covers_failed_and_planned(self, capsys):
        mod._print_security_repair_preview(
            {
                "tickets": [
                    {"key": "K-1", "status": "failed", "error": "denied"},
                    {
                        "key": "K-2",
                        "status": "planned",
                        "current_assignee": "owner",
                        "current_security": None,
                        "current_components": [],
                        "target_components": ["DevOps"],
                    },
                ]
            }
        )
        output = capsys.readouterr().out
        assert "FAILED — denied" in output
        assert "K-2" in output and "DevOps" in output

    def test_cmd_repair_security_requires_sync_result(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {}))
        with pytest.raises(RuntimeError, match="No Jira sync result"):
            mod.cmd_repair_security("K-1", apply=False)

    def test_cmd_repair_security_handles_created_without_matching_proposal(self, monkeypatch, tmp_path):
        (tmp_path / "jira_sync.json").write_text(json.dumps({"proposed_creations": [], "created": [{"key": "K-1"}]}))
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {}))
        with pytest.raises(RuntimeError, match="not all present"):
            mod.cmd_repair_security("K-1", apply=False)

    def test_cmd_repair_security_returns_failure_status(self, monkeypatch, tmp_path):
        (tmp_path / "jira_sync.json").write_text(
            json.dumps(
                {
                    "proposed_creations": [{"group_id": "g", "jira_components": []}],
                    "created": [{"key": "K-1", "group_id": "g"}],
                }
            )
        )
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {}))
        monkeypatch.setattr(
            mod,
            "repair_conforma_ticket_security",
            lambda keys, **kwargs: {"failed": [{"error": "denied"}], "tickets": []},
        )
        assert mod.cmd_repair_security("K-1", apply=True) == 1

    def test_cmd_repair_security_rejects_unknown_keys(self, monkeypatch, tmp_path):
        (tmp_path / "jira_sync.json").write_text(json.dumps({"proposed_creations": [], "created": []}))
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {}))
        with pytest.raises(RuntimeError, match="not all present"):
            mod.cmd_repair_security("RHOAIENG-1", apply=False)

    def test_cmd_repair_security_prints_preview(self, monkeypatch, tmp_path, capsys):
        (tmp_path / "jira_sync.json").write_text(
            json.dumps(
                {
                    "proposed_creations": [{"group_id": "g", "jira_components": ["DevOps"]}],
                    "created": [{"key": "RHOAIENG-1", "group_id": "g"}],
                }
            )
        )
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {}))
        monkeypatch.setattr(
            mod,
            "repair_conforma_ticket_security",
            lambda keys, apply, desired_components: {"failed": [], "tickets": []},
        )
        assert mod.cmd_repair_security("RHOAIENG-1", apply=False) == 0
        assert "Apply these exact security" in capsys.readouterr().out

    def test_version_evidence_ignores_invalid_values_and_unparseable_text(self, monkeypatch):
        monkeypatch.setattr(mod.conforma_release_component_ops, "parse_release", lambda value: None)
        monkeypatch.setattr(mod.conforma_release_component_ops, "parse_component", lambda value: {})
        ticket = {
            "fix_versions": [None, "   "],
            "target_versions": [None, "   "],
            "affected_versions": [],
            "summary": "component-v3-6",
            "description": "rhoai-3.6",
            "components": ["component-v3-6"],
        }
        assert mod._version_values(ticket) == []
        assert mod._version_evidence(ticket, "rhoai-3.6") == []

    def test_classification_uses_jira_component_intersection(self, monkeypatch):
        ticket = {
            "summary": "unrelated text",
            "description": "rhoai-3.6",
            "components": ["AI-Guardrails"],
            "target_versions": ["rhoai-3.6"],
            "labels": [],
        }
        result = mod.classify_ticket_evidence(
            ticket,
            _violation(rule="different-rule", uncovered_components=["unknown-v3-6"], jira_components=["AI-Guardrails"]),
            "rhoai-3.6",
        )
        assert result["component_match"] is True
        assert result["classification"] == "possible_conforma_related"
        no_intersection = dict(ticket, components=["Other"])
        result = mod.classify_ticket_evidence(
            no_intersection,
            _violation(rule="different-rule", uncovered_components=["unknown-v3-6"], jira_components=["AI-Guardrails"]),
            "rhoai-3.6",
        )
        assert result["component_match"] is False

    def test_evidence_sources_and_adjudication_negative_paths(self, monkeypatch):
        ticket = {"summary": "no match", "description": "", "labels": ["conforma"], "components": []}
        monkeypatch.setattr(mod, "discover_conforma_tickets", lambda **kwargs: [ticket])
        result = mod.discover_conforma_evidence(
            [_violation(rule="other-rule", uncovered_components=[])],
            "rhoai-3.6",
            adjudicator=lambda payload: {
                "decision": "general",
                "confidence": "high",
                "evidence_references": [],
            },
        )
        assert result[0]["match_sources"] == ["label"]
        assert result[0]["adjudication"]["status"] == "insufficient_evidence"

    def test_audit_ticket_records_mapping_and_evidence_fetch_errors(self, monkeypatch):
        ticket = {"key": "UNKNOWN-1", "summary": "", "description": "", "labels": []}
        monkeypatch.setattr(mod.jira_ops, "search_issues", lambda *args, **kwargs: {"issues": [ticket]})
        monkeypatch.setattr(
            mod.conforma_jira_mapping_ops,
            "load_project_mapping",
            lambda: {"mapping_version": "v1", "projects": {}},
        )
        monkeypatch.setattr(mod.jira_ops, "get_comments", lambda key: {"ok": False})
        monkeypatch.setattr(mod.jira_ops, "get_issue_history", lambda key: {"ok": False})
        result = mod.audit_ticket_evidence("UNKNOWN-1", _violation(), "rhoai-3.6")
        assert result["ticket"]["jira_field_mapping_status"] == "unavailable"
        assert result["ticket"]["comment_evidence_error"] == "unknown error"
        assert result["ticket"]["history_evidence_error"] == "unknown error"

    def test_repair_index_handles_missing_components_without_mapping_and_closed_target(self, monkeypatch):
        ticket = {
            "key": "K-1",
            "summary": "unrelated",
            "description": "",
            "labels": ["conforma"],
            "priority": "Blocker",
            "components": [],
            "target_versions": [],
            "status": "Closed",
        }
        monkeypatch.setattr(mod, "self_heal_labels", lambda tickets: [])
        monkeypatch.setattr(mod, "resolve_target_version", lambda release: release)
        monkeypatch.setattr(mod.component_catalog_ops, "resolve_jira_components", lambda *args: {})
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: pytest.fail("no update expected"))
        assert mod.repair_index([ticket], "rhoai-3.6", []) == []

    def test_discover_candidates_handles_duplicate_passes_and_successful_details(self, monkeypatch):
        calls = []

        def search(jql, **kwargs):
            calls.append(jql)
            return {
                "issues": [dict(OPEN_TICKET), dict(OPEN_TICKET)],
                "total": 1,
                "pages": [{"page": 0, "count": 1, "is_last": True, "has_next_page_token": False}],
                "complete": True,
            }

        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", search)
        monkeypatch.setattr(mod.conforma_mr_ops, "discover_jira_references", lambda: [])
        monkeypatch.setattr(mod.jira_ops, "get_comments", lambda key: {"ok": True, "comments": []})
        monkeypatch.setattr(mod.jira_ops, "get_issue_history", lambda key: {"ok": True, "history": []})
        result = mod.discover_conforma_candidates([_violation()], "rhoai-3.6", include_details=True)
        assert len(result["tickets"]) == 1
        assert len(calls) == 4
        assert result["tickets"][0]["comment_evidence_status"] == "available"

    def test_discover_candidates_handles_empty_rule_and_component_clauses(self, monkeypatch):
        monkeypatch.setattr(
            mod.jira_ops,
            "search_issues_paginated",
            lambda *args, **kwargs: {"issues": [], "total": 0, "pages": [], "complete": True},
        )
        monkeypatch.setattr(mod.conforma_mr_ops, "discover_jira_references", lambda: [])
        result = mod.discover_conforma_candidates([{"rule": "", "uncovered_components": [""]}], "")
        assert result["tickets"] == []

    def test_discover_candidates_marks_duplicate_direct_reference(self, monkeypatch):
        def search(jql, **kwargs):
            issue = dict(OPEN_TICKET)
            return {"issues": [issue], "total": 1, "pages": [], "complete": True}

        monkeypatch.setattr(mod.jira_ops, "search_issues_paginated", search)
        monkeypatch.setattr(
            mod.conforma_mr_ops,
            "discover_jira_references",
            lambda: [{"key": OPEN_TICKET["key"], "source": "merge_request"}],
        )
        result = mod.discover_conforma_candidates([_violation()], "rhoai-3.6")
        assert result["tickets"][0]["match_sources"].count("direct_reference") == 1

    def test_discover_tickets_does_not_annotate_unreferenced_ticket(self, monkeypatch):
        monkeypatch.setattr(mod.jira_ops, "search_issues", lambda *args, **kwargs: {"issues": [dict(OPEN_TICKET)]})
        monkeypatch.setattr(
            mod.conforma_mr_ops,
            "discover_jira_references",
            lambda: [{"key": "RHOAIENG-999", "source": "merge_request"}],
        )
        calls = []

        def search_referenced(jql, **kwargs):
            calls.append(jql)
            return {"issues": [] if jql.startswith("key in") else [dict(OPEN_TICKET)]}

        monkeypatch.setattr(mod.jira_ops, "search_issues", search_referenced)
        assert mod.discover_conforma_tickets(violations=[_violation()], release="rhoai-3.6")
        assert calls[-1] == "key in (RHOAIENG-999)"

    def test_sync_requires_preview_before_any_creation(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mod, "_load_context", lambda: (tmp_path, {"application": {"release": "rhoai-3.6"}}))
        monkeypatch.setattr(mod.jira_ops, "create_issue", lambda **kwargs: pytest.fail("creation attempted"))
        with pytest.raises(RuntimeError, match="dry-run preview"):
            mod.sync(apply=True)

    def test_sync_previews_existing_ticket_checklist_update_only(self, monkeypatch, tmp_path):
        _patch_sync_env(monkeypatch, tmp_path, tickets=[OPEN_TICKET], violations=[_violation()])
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: pytest.fail("ticket updated"))
        result = mod.sync()
        assert result["proposed_creations"] == []
        assert result["proposed_checklist_updates"][0]["key"] == OPEN_TICKET["key"]

    def test_unattended_sync_preview_has_no_question_and_continues(self, monkeypatch, tmp_path):
        context = {
            "environment": "prod",
            "application": {"release": "rhoai-3.6"},
            "execution_mode": "unattended_all_writes",
        }
        _patch_sync_env(monkeypatch, tmp_path, tickets=[], violations=[_violation()], context=context)

        result = mod.sync()

        assert result["unattended_action"] == "continue"
        assert "user_question" not in result
        assert result["proposed_creations"]

    def test_unattended_sync_preview_with_no_changes_continues_without_a_question(self, monkeypatch, tmp_path):
        context = {
            "environment": "prod",
            "application": {"release": "rhoai-3.6"},
            "execution_mode": "unattended_all_writes",
        }
        run_dir = _patch_sync_env(monkeypatch, tmp_path, tickets=[], violations=[], context=context)

        result = mod.sync()
        preview = mod.validate_jira_creation_preview(run_dir, context, allow_in_progress=False)

        assert result["proposed_creations"] == []
        assert result["proposed_checklist_updates"] == []
        assert "user_question" not in result
        assert preview["unattended_action"] == "continue"
        assert "user_question" not in preview

    def test_sync_does_not_link_prior_issue_without_key(self, monkeypatch, tmp_path):
        _run_dir, _preview, _context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[], violations=[_violation()]
        )
        _mock_create_success(monkeypatch)
        monkeypatch.setattr(mod.jira_ops, "link_issues", lambda *args, **kwargs: pytest.fail("no link expected"))
        _patch_empty_reconciliation(monkeypatch)
        result = mod.sync(apply=True)
        assert result["created"]

    def test_main_prefill_dispatch_returns_command_result(self, monkeypatch):
        self = TestMain()
        self._set_argv(monkeypatch, "prefill-url", "--rule", "r", "--components", "a", "--project-id", "1")
        monkeypatch.setattr(mod, "cmd_prefill_url", lambda rule, components, project_id: 7)
        assert mod.main() == 7

    def test_main_returns_zero_for_unhandled_command(self, monkeypatch):
        monkeypatch.setattr(
            mod.argparse.ArgumentParser, "parse_args", lambda self: type("Args", (), {"command": "other"})()
        )
        assert mod.main() == 0

    def test_main_dispatches_security_repair(self, monkeypatch):
        self = TestMain()
        self._set_argv(monkeypatch, "repair-conforma-ticket-security", "--keys", "K-1")
        monkeypatch.setattr(mod, "cmd_repair_security", lambda keys, apply: 7)
        assert mod.main() == 7


class TestUnattendedWriteAuthorization:
    def test_ticket_sync_passes_exact_preview_fingerprint_to_authorizer(self, monkeypatch, tmp_path):
        run_dir, preview, _context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[], violations=[_violation()]
        )
        authorization_calls = []

        def authorize(run, action, fingerprint):
            authorization_calls.append((run, action, fingerprint))
            return {"authorized": True, "source": "interactive_confirmation", "reason": "confirmed"}

        monkeypatch.setattr(mod.conforma_context_ops, "resolve_write_authorization", authorize)
        monkeypatch.setattr(
            mod,
            "create_violation_ticket_with_retries",
            lambda *args, **kwargs: {
                "status": "created",
                "attempts": 1,
                "created": {"key": "RHAI-90000", "url": f"{JIRA_BASE}/browse/RHAI-90000"},
            },
        )

        result = mod.sync(apply=True)
        assert result["write_authorization"] == {
            "authorized": True,
            "source": "interactive_confirmation",
            "reason": "confirmed",
        }
        assert authorization_calls == [(run_dir, "jira_sync", preview["preview_fingerprint"])]

    def test_private_ticket_apply_path_also_requires_authorization(self, monkeypatch, tmp_path):
        run_dir, preview, context, _updates = _run_preview(monkeypatch, tmp_path, tickets=[], violations=[_violation()])
        calls = []
        monkeypatch.setattr(mod, "create_violation_ticket_with_retries", lambda *args, **kwargs: calls.append(args))
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "resolve_write_authorization",
            lambda *args, **kwargs: {"authorized": False, "reason": "interactive_confirmation_required"},
        )

        with pytest.raises(mod.JiraCreationPreviewError, match="authorization"):
            mod._apply_preview(run_dir, context, preview)

        assert calls == []

    def test_ticket_sync_rejects_apply_without_authorization_before_jira_writes(self, monkeypatch, tmp_path):
        run_dir, preview, _context, _updates = _run_preview(
            monkeypatch, tmp_path, tickets=[], violations=[_violation()]
        )
        calls = []
        monkeypatch.setattr(mod.jira_ops, "create_issue", lambda **kwargs: calls.append(("create", kwargs)))
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: calls.append(("update", args)))
        authorization_calls = []

        def deny(run, action, fingerprint):
            authorization_calls.append((run, action, fingerprint))
            return {"authorized": False, "source": "none", "reason": "interactive_confirmation_required"}

        monkeypatch.setattr(mod.conforma_context_ops, "resolve_write_authorization", deny)

        with pytest.raises(mod.JiraCreationPreviewError, match="authorization"):
            mod.sync(apply=True)

        assert calls == []
        assert authorization_calls == [(run_dir, "jira_sync", preview["preview_fingerprint"])]

    def test_label_apply_rejects_missing_authorization_before_jira_writes(self, monkeypatch, tmp_path):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        monkeypatch.setattr(
            mod,
            "_load_context",
            lambda: (run_dir, {"execution_mode": "interactive", "application": {"release": "rhoai-3.6"}}),
        )
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [{"key": "K-1", "labels": [], "summary": "Conforma issue"}],
        )
        calls = []
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: calls.append((args, kwargs)))
        authorization_calls = []

        def deny(run, action, fingerprint):
            authorization_calls.append((run, action, fingerprint))
            return {"authorized": False, "source": "none", "reason": "interactive_confirmation_required"}

        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})
        _prepare_label_preview_for_apply(monkeypatch)
        monkeypatch.setattr(mod.conforma_context_ops, "resolve_write_authorization", deny)

        with pytest.raises(RuntimeError, match="authorization"):
            mod.label_conforma_tickets(apply=True)

        assert calls == []
        assert authorization_calls[0][0:2] == (run_dir, "jira_labelling")
        assert authorization_calls[0][2]

    def test_label_apply_rejects_stale_preview_before_authorization(self, monkeypatch, tmp_path):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        context = {"application": {"release": "rhoai-3.6"}}
        monkeypatch.setattr(mod, "_load_context", lambda: (run_dir, context))
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [{"key": "K-1", "labels": [], "summary": "Conforma issue"}],
        )
        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})
        _prepare_label_preview_for_apply(monkeypatch)
        _run_dir, prepared_context = mod._load_context()
        prepared_context["steps"]["jira_labelling"]["preview_fingerprint"] = "stale-preview"
        calls = []
        monkeypatch.setattr(mod.jira_ops, "update_issue", lambda *args, **kwargs: calls.append(args))
        monkeypatch.setattr(
            mod.conforma_context_ops,
            "resolve_write_authorization",
            lambda *args, **kwargs: pytest.fail("stale preview must be rejected before authorization"),
        )

        with pytest.raises(RuntimeError, match="missing or stale"):
            mod.label_conforma_tickets(apply=True)

        assert calls == []

    def test_label_apply_authorizes_exact_preview_before_writing(self, monkeypatch, tmp_path):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        context = {"application": {"release": "rhoai-3.6"}}
        monkeypatch.setattr(mod, "_load_context", lambda: (run_dir, context))
        monkeypatch.setattr(
            mod,
            "discover_conforma_tickets",
            lambda **kwargs: [{"key": "K-1", "labels": ["other"], "summary": "Conforma issue"}],
        )
        monkeypatch.setattr(mod.conforma_context_ops, "update_step", lambda *args, **kwargs: {})
        preview = _prepare_label_preview_for_apply(monkeypatch)
        calls = []
        monkeypatch.setattr(
            mod.jira_ops,
            "update_issue",
            lambda key, labels=None: calls.append((key, labels)) or {"key": key, "updated": ["labels"]},
        )
        monkeypatch.setattr(
            mod.jira_ops,
            "get_issue",
            lambda key, fields=None: {"key": key, "labels": ["other", "conforma", "conforma-violation"]},
        )
        authorization_calls = []
        authorization = {"authorized": True, "source": "interactive_confirmation", "reason": "confirmed"}

        def authorize(run, action, fingerprint):
            authorization_calls.append((run, action, fingerprint))
            return authorization

        monkeypatch.setattr(mod.conforma_context_ops, "resolve_write_authorization", authorize)

        result = mod.label_conforma_tickets(apply=True)

        assert authorization_calls == [(run_dir, "jira_labelling", preview["preview_fingerprint"])]
        assert calls == [("K-1", ["other", *preview["actions"][0]["add"]])]
        assert result["write_authorization"] == authorization

    def test_cli_ticket_sync_defaults_to_preview(self, monkeypatch):
        applied = []
        monkeypatch.setattr(
            "sys.argv",
            ["conforma_jira_ticket_ops.py", "create-jiras-for-conforma-violations"],
        )
        monkeypatch.setattr(mod, "sync", lambda apply=False: applied.append(apply) or {"actions": [], "violations": []})

        assert mod.main() == 0
        assert applied == [False]

    def test_cli_ticket_sync_apply_flag_selects_write_path(self, monkeypatch):
        applied = []
        monkeypatch.setattr(
            "sys.argv",
            ["conforma_jira_ticket_ops.py", "create-jiras-for-conforma-violations", "--apply"],
        )
        monkeypatch.setattr(mod, "sync", lambda apply=False: applied.append(apply) or {"actions": [], "violations": []})

        assert mod.main() == 0
        assert applied == [True]
