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
