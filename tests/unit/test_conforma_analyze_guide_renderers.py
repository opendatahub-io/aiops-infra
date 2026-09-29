from __future__ import annotations

import guide_renderers as renderers
import analyze_csv_report as analysis


def test_guide_renderer_owner_exercises_catalog_and_fallback_matching():
    catalog = {
        "violations": [{"conforma_rule_codes": ["rule.base"], "id": "entry"}],
        "fallback_references": [{"code_prefix": "rule", "url": "https://example"}],
        "known_false_alerts": [{"conforma_rule_codes": ["rule.base"], "applies_to": "component-*"}],
    }
    assert renderers._match_catalog_entry("rule.base:detail", catalog)["id"] == "entry"
    assert renderers._match_fallback_reference("rule.base", catalog)["url"] == "https://example"
    assert renderers._match_known_false_alert("rule.base", "component-a", catalog) is not None
    assert renderers._match_known_false_alert(
        "rule.base", "other-component", {"known_false_alerts": [{"conforma_rule_codes": ["rule.base"], "applies_to": "component-*"}]}
    ) is None
    assert renderers._match_known_false_alert("rule.base", "component-a", {"known_false_alerts": [{"conforma_rule_codes": ["rule.base"]}]}) is None


def test_guide_renderer_owner_exercises_small_helpers():
    assert renderers._truncate_detail("abcdef", 4) == "abcd…"
    assert renderers._truncate_detail("abc", 4) == "abc"
    assert renderers._violation_count("rule:detail", "component", {}) == 1


def test_guide_renderer_direct_field_and_resolution_renderers():
    header = renderers.render_metadata_header(
        "rhoai-3.5",
        "report.csv",
        "2026-09-29",
        policy_files=[{"name": "policy.yaml", "url": "https://policy"}],
        environment="prod",
        end_of_support="2027-01-01",
        code_freeze_date="2026-10-01",
        upcoming_release_date="2026-09-01",
        total_violations=12,
        source_csv_rows=15,
        ai_model="model<&",
    )
    assert "policy.yaml" in header and "Already passed" in header and "model&lt;&amp;" in header

    lines: list[str] = []
    renderers.render_csv_source_fields(lines, {"descriptions": ["description"], "messages": ["message"], "solution": "solution"})
    renderers.render_cataloged_violation(
        lines,
        {
            "triage_note": "context",
            "fix_steps": [{"action": "fix", "reference": "https://docs", "where": "source"}],
            "exception_context": {"when_to_exception": "only when needed"},
        },
        {},
    )
    renderers.render_uncataloged_violation(lines, {"title": "title"}, {"doc_urls": ["https://docs"], "guidance": "guide"})
    assert "Description" in "\n".join(lines) and "Exception only if" in "\n".join(lines)

    confirmation = "| Field | Value |\n|---|---|\n| **Source CSV** | report.csv |\n"
    confirmed = renderers.render_metadata_header("rhoai-3.5", "report.csv", "", confirmation_display=confirmation)
    assert "Generated" in confirmed
    assert "Generated" in renderers.render_metadata_header("rhoai-3.5", "report.csv", "", confirmation_display="| Field | Value |\n|---|---|\n")


def test_guide_renderer_direct_jira_and_tooling_paths():
    sync = {
        "violations": [
            {
                "rule": "rule",
                "uncovered_components": ["component"],
                "groups": [
                    {
                        "konflux_components": ["component"],
                        "existing": {"key": "JIRA-1", "url": "https://jira"},
                        "prior_issues": [{"key": "JIRA-2", "url": "https://jira/2"}],
                        "created": {"key": "JIRA-3", "url": "https://jira/3"},
                    }
                ],
            }
        ]
    }
    assert renderers._sync_component_cells(sync["violations"][0], "component")[0]
    lines: list[str] = []
    renderers.render_jira_tickets(lines, {"rule": "rule"}, sync)
    assert "JIRA-1" in "\n".join(lines)
    result = analysis.AnalysisResult(
        upcoming_violations=[object()],
        upcoming_by_code={"rule": {"count": 1, "min_days_remaining": 0, "earliest_effective_on": "2026-09-29", "affected_components": ["a", "b", "c", "d", "e", "f"]}},
    )
    assert "OVERDUE" in renderers.render_warnings_section(result, {})
    assert "stale" in renderers.render_tooling_health({"tools": [{"name": "tool", "health": {"status": "error"}}]})


def test_guide_renderer_empty_warning_and_jira_prefill_paths():
    empty = renderers.render_key_takeaways(
        {}, analysis.AnalysisResult(upcoming_violations=None), {}
    )
    assert "No warning records" in empty or "warnings" in empty.lower()
    sync_entry = {
        "groups": [
            {
                "konflux_components": ["component-v3-5"],
                "create_url": "https://jira/create",
                "related_search_url": "https://jira/search",
                "unique_labels": ["component-label"],
            }
        ]
    }
    refs, create_url, related_url, label = renderers._sync_component_cells(sync_entry, "component-v3-5")
    assert refs == []
    assert create_url == "https://jira/create"
    assert related_url == "https://jira/search"
    assert label == "component-label"


def test_guide_renderer_remaining_direct_branch_paths():
    assert renderers._jira_sync_entry({"violations": [{"rule": "rule", "groups": [{}]}]}, "rule") is None
    lines: list[str] = []
    renderers.render_csv_source_fields(lines, {"messages": ["message"]})
    renderers.render_csv_source_fields(lines, {"solution": "solution"})
    renderers.render_cataloged_violation(lines, {"exception_context": {"when_to_exception": "only"}}, {})
    renderers.render_uncataloged_violation(lines, {"title": "title"}, {"guidance": "guide"})
    renderers.render_uncataloged_violation(lines, {}, {"doc_urls": ["https://docs"]})
    assert "Guidance" in "\n".join(lines)

    sync_entry = {
        "groups": [
            {"konflux_components": ["component"], "related_search_url": "https://jira/one", "unique_labels": ["one"]},
            {"konflux_components": ["component"], "related_search_url": "https://jira/two", "unique_labels": ["two"]},
        ]
    }
    assert renderers._sync_component_cells(sync_entry, "component")[2] == "https://jira/one"
    lines = []
    renderers.render_jira_tickets(
        lines,
        {"rule": "rule"},
        {"violations": [{"rule": "rule", "uncovered_components": ["component"], "groups": [{"prior_issues": [{"key": "JIRA-1"}, {"key": "JIRA-1"}]}]}]},
    )
    assert "JIRA-1" in "\n".join(lines)

    warning_result = analysis.AnalysisResult(
        upcoming_violations=[object()],
        upcoming_by_code={"rule": {"count": 1, "min_days_remaining": 1, "earliest_effective_on": "2026-10-01", "affected_components": ["a", "b"]}},
    )
    assert "`a`, `b`" in renderers.render_warnings_section(warning_result, {})
    assert "| tool | HEALTHY |" in renderers.render_tooling_health({"tools": [{"name": "tool", "health": {"status": "healthy"}}]})

    details = [f"detail-{index}" for index in range(16)]
    renderers.render_key_takeaways(
        {"violations": [{"rule": "rule", "coverage": "not_covered", "all_components": ["component"], "uncovered_components": ["component"]}]},
        analysis.AnalysisResult(total_violations=1),
        {("rule", "component"): 1},
        source_records=[{"code": "rule", "component_name": "component", "semantic_detail": detail} for detail in details],
    )
    renderers.render_resolution_guide(
        {"violations": [{"rule": "rule", "total_components": 1, "coverage": "not_covered", "all_components": ["component"], "uncovered_components": ["component"]}]},
        {"violations": []},
        detail_lookup={("rule", "component"): ["same", "same"]},
    )


def test_guide_renderer_bucket_expiry_branches():
    expiring = {
        "rule": "rule-a",
        "coverage": "fully_covered",
        "all_components": ["component"],
        "uncovered_components": [],
        "open_merge_requests": [
            {"mr_components": ["component"], "effective_until_by_component": {"component": "not-a-date"}}
        ],
        "exception_expiry": {"is_permanent": False, "earliest_expiry": "2026-09-30"},
        "exception_details_by_component": [{"component": "component", "effective_until": "2026-09-01"}],
        "exception_matches": [
            {"effective_until": "2026-09-30", "value": "rule-a:detail", "component": "component"},
            {"effective_until": "not-a-date"},
            {"effective_until": "2027-01-01"},
        ],
    }
    buckets = renderers._compute_violation_buckets(
        {"violations": [expiring]},
        analysis.AnalysisResult(total_violations=1),
        {("rule-a", "component"): 1},
        upcoming_release_date="2026-10-01",
    )
    assert buckets["expiring_mr_insufficient"]
    assert buckets["expiring_soon"][0][3] == " (rule-a:detail; component: component)"

    late = dict(expiring, rule="rule-late", exception_expiry={"is_permanent": False, "earliest_expiry": "2027-01-01"})
    empty_suffix = dict(expiring, rule="rule-soon", exception_matches=[{"effective_until": "2026-09-30", "value": "rule-soon"}])
    buckets = renderers._compute_violation_buckets(
        {"violations": [late, empty_suffix]},
        analysis.AnalysisResult(total_violations=2),
        {("rule-late", "component"): 1, ("rule-soon", "component"): 1},
    )
    assert buckets["expiring_soon"][0][3] == ""
