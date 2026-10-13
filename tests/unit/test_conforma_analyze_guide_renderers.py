from __future__ import annotations

import guide_renderers as renderers
import analyze_csv_report as analysis


def _jira_creation_result_with_all_outcomes() -> dict:
    outcomes = (
        ("created", "rule.created", "component-created", "RHOAIENG-101"),
        ("skipped", "rule.skipped", "component-skipped", "RHOAIENG-102"),
        ("failed", "rule.failed", "component-failed", None),
        ("uncertain", "rule.uncertain", "component-uncertain", None),
    )
    result = {
        "status": "jira_creation_partial_failure",
        "preview_id": "preview-1",
        "violations": [],
        "created": [],
        "skipped": [],
        "failed": [],
        "uncertain": [],
    }
    for outcome, rule, component, key in outcomes:
        group_id = f"{outcome}-group"
        violation = {
            "rule": rule,
            "coverage": "not_covered",
            "uncovered_components": [component],
            "groups": [
                {
                    "group_id": group_id,
                    "konflux_components": [component],
                    "outcome": outcome,
                }
            ],
        }
        result["violations"].append(violation)
        record = {"group_id": group_id, "rule": rule, "konflux_components": [component]}
        if outcome == "created":
            record.update({"key": key, "url": "https://jira/101", "summary": "Created summary"})
            result["created"].append(record)
        elif outcome == "skipped":
            record.update(
                {
                    "reason": "existing_open_ticket",
                    "ticket": {"key": key, "url": "https://jira/102"},
                }
            )
            result["skipped"].append(record)
        elif outcome == "failed":
            record.update({"reason": "creation_failed", "attempts": 3, "error": "Jira rejected the request"})
            result["failed"].append(record)
        else:
            record.update({"reason": "verification_uncertain", "error": "Jira response was ambiguous"})
            result["uncertain"].append(record)
    return result


def test_guide_renderer_owner_exercises_catalog_and_fallback_matching():
    catalog = {
        "violations": [{"conforma_rule_codes": ["rule.base"], "id": "entry"}],
        "fallback_references": [{"code_prefix": "rule", "url": "https://example"}],
        "known_false_alerts": [{"conforma_rule_codes": ["rule.base"], "applies_to": "component-*"}],
    }
    assert renderers._match_catalog_entry("rule.base:detail", catalog)["id"] == "entry"
    assert renderers._match_fallback_reference("rule.base", catalog)["url"] == "https://example"
    assert renderers._match_known_false_alert("rule.base", "component-a", catalog) is not None
    assert (
        renderers._match_known_false_alert(
            "rule.base",
            "other-component",
            {"known_false_alerts": [{"conforma_rule_codes": ["rule.base"], "applies_to": "component-*"}]},
        )
        is None
    )
    assert (
        renderers._match_known_false_alert(
            "rule.base", "component-a", {"known_false_alerts": [{"conforma_rule_codes": ["rule.base"]}]}
        )
        is None
    )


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
    renderers.render_csv_source_fields(
        lines, {"descriptions": ["description"], "messages": ["message"], "solution": "solution"}
    )
    renderers.render_cataloged_violation(
        lines,
        {
            "triage_note": "context",
            "fix_steps": [{"action": "fix", "reference": "https://docs", "where": "source"}],
            "exception_context": {"when_to_exception": "only when needed"},
        },
        {},
    )
    renderers.render_uncataloged_violation(
        lines, {"title": "title"}, {"doc_urls": ["https://docs"], "guidance": "guide"}
    )
    assert "Description" in "\n".join(lines) and "Exception only if" in "\n".join(lines)

    confirmation = "| Field | Value |\n|---|---|\n| **Source CSV** | <will be resolved after fetching the CSV file in the next steps> |\n"
    confirmed = renderers.render_metadata_header(
        "rhoai-3.5",
        "report.csv",
        "2026-09-29",
        source_sha="abc123",
        confirmation_display=confirmation,
        target_version="3.6 GA RHOAI RELEASE",
    )
    assert "Generated" in confirmed
    assert (
        "[conforma-violations-report.csv](https://github.com/red-hat-data-services/conforma-reporter/blob/abc123/report.csv)"
        in confirmed
    )
    assert "conforma-violation JIRAs for this release" in confirmed
    assert "Generated" in renderers.render_metadata_header(
        "rhoai-3.5", "report.csv", "", confirmation_display="| Field | Value |\n|---|---|\n"
    )
    assert "conforma-violation JIRAs for this release" in renderers.render_metadata_header(
        "rhoai-3.5", "", "2026-09-29", target_version="3.6 GA RHOAI RELEASE"
    )
    no_source_path = renderers.render_metadata_header(
        "rhoai-3.5",
        "",
        "2026-09-29",
        confirmation_display="| Field | Value |\n|---|---|\n",
        source_csv_rows=3,
        total_violations=2,
    )
    assert "3" in no_source_path and "2" in no_source_path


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
                        "created": {
                            "key": "JIRA-3",
                            "url": "https://jira/3",
                            "link_warnings": [{"key": "JIRA-2", "error": "unsupported link type"}],
                        },
                    }
                ],
            }
        ]
    }
    assert renderers._sync_component_cells(sync["violations"][0], "component")[0]
    lines: list[str] = []
    renderers.render_jira_tickets(lines, {"rule": "rule"}, sync)
    assert "JIRA-1" in "\n".join(lines)
    assert "Related-ticket link warnings" in "\n".join(lines)
    assert "unsupported link type" in "\n".join(lines)
    result = analysis.AnalysisResult(
        upcoming_violations=[object()],
        upcoming_by_code={
            "rule": {
                "count": 1,
                "min_days_remaining": 0,
                "earliest_effective_on": "2026-09-29",
                "affected_components": ["a", "b", "c", "d", "e", "f"],
            }
        },
    )
    assert "OVERDUE" in renderers.render_warnings_section(result, {})
    assert "stale" in renderers.render_tooling_health({"tools": [{"name": "tool", "health": {"status": "error"}}]})


def test_guide_renderer_empty_warning_and_jira_prefill_paths():
    empty = renderers.render_key_takeaways({}, analysis.AnalysisResult(upcoming_violations=None), {})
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
        {
            "violations": [
                {
                    "rule": "rule",
                    "uncovered_components": ["component"],
                    "groups": [{"prior_issues": [{"key": "JIRA-1"}, {"key": "JIRA-1"}]}],
                }
            ]
        },
    )
    assert "JIRA-1" in "\n".join(lines)

    warning_result = analysis.AnalysisResult(
        upcoming_violations=[object()],
        upcoming_by_code={
            "rule": {
                "count": 1,
                "min_days_remaining": 1,
                "earliest_effective_on": "2026-10-01",
                "affected_components": ["a", "b"],
            }
        },
    )
    assert "`a`, `b`" in renderers.render_warnings_section(warning_result, {})
    assert "| tool | HEALTHY |" in renderers.render_tooling_health(
        {"tools": [{"name": "tool", "health": {"status": "healthy"}}]}
    )

    details = [f"detail-{index}" for index in range(16)]
    renderers.render_key_takeaways(
        {
            "violations": [
                {
                    "rule": "rule",
                    "coverage": "not_covered",
                    "all_components": ["component"],
                    "uncovered_components": ["component"],
                }
            ]
        },
        analysis.AnalysisResult(total_violations=1),
        {("rule", "component"): 1},
        source_records=[
            {"code": "rule", "component_name": "component", "semantic_detail": detail} for detail in details
        ],
    )
    renderers.render_resolution_guide(
        {
            "violations": [
                {
                    "rule": "rule",
                    "total_components": 1,
                    "coverage": "not_covered",
                    "all_components": ["component"],
                    "uncovered_components": ["component"],
                }
            ]
        },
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
    empty_suffix = dict(
        expiring, rule="rule-soon", exception_matches=[{"effective_until": "2026-09-30", "value": "rule-soon"}]
    )
    buckets = renderers._compute_violation_buckets(
        {"violations": [late, empty_suffix]},
        analysis.AnalysisResult(total_violations=2),
        {("rule-late", "component"): 1, ("rule-soon", "component"): 1},
    )
    assert buckets["expiring_soon"][0][3] == ""


def test_pending_jira_preview_is_pending_and_not_created():
    pending = {
        "status": "jira_creation_pending_confirmation",
        "preview_id": "preview-pending",
        "proposed_creations": [
            {
                "group_id": "pending-group",
                "rule": "rule.pending",
                "jira_component": "AI Safety",
                "konflux_components": ["component-pending"],
                "summary": "Pending proposed Jira summary",
                "create_url": "https://jira/create-pending",
            }
        ],
        "created": [],
        "skipped": [],
        "failed": [],
        "uncertain": [],
    }

    lines: list[str] = []
    renderers.render_jira_tickets(lines, {"rule": "rule.pending"}, pending)
    rendered = "\n".join(lines)

    assert "pending confirmation" in rendered.lower()
    assert "Pending proposed Jira summary" in rendered
    assert "https://jira/create-pending" in rendered
    assert "created this run" not in rendered.lower()

    resolution = renderers.render_resolution_guide(
        {"violations": []},
        {"violations": []},
        jira_sync=pending,
    )
    assert "Pending proposed Jira summary" in resolution


def test_jira_creation_outcomes_render_for_every_violation():
    result = _jira_creation_result_with_all_outcomes()
    coverage = {
        "violations": [
            {
                "rule": entry["rule"],
                "title": entry["rule"],
                "total_components": 1,
                "all_components": entry["uncovered_components"],
                "uncovered_components": entry["uncovered_components"],
                "covered_components": [],
                "covered_count": 0,
                "coverage": "not_covered",
                "open_merge_requests": [],
                "open_jira_tickets": [],
            }
            for entry in result["violations"]
        ],
        "component_owners": {},
    }

    rendered = renderers.render_resolution_guide(coverage, {"violations": []}, jira_sync=result)

    for rule in ("rule.created", "rule.skipped", "rule.failed", "rule.uncertain"):
        assert rule in rendered
    for outcome_label in ("Created", "Skipped", "Failed", "Uncertain"):
        assert outcome_label in rendered
    assert "RHOAIENG-101" in rendered
    assert "RHOAIENG-102" in rendered
    assert "Jira rejected the request" in rendered
    assert "Jira response was ambiguous" in rendered


def test_jira_sync_fallback_and_outcome_matching_paths():
    entry = {
        "rule": "rule.base:detail",
        "groups": [{"group_id": "failed-group", "konflux_components": ["component"]}],
    }
    sync = {
        "violations": [entry],
        "failed": [{"group_id": "failed-group", "reason": "creation failed"}, {"error": "ignored"}],
    }

    assert renderers._jira_sync_entry(sync, "rule.base:other") is entry

    lines: list[str] = []
    renderers.render_jira_tickets(lines, {"rule": "rule.base:other"}, sync)
    assert "creation failed" in "\n".join(lines)

    pending_without_proposals = {
        "status": "jira_creation_pending_confirmation",
        "proposed_creations": [],
        "violations": [entry],
        "failed": [{"group_id": "failed-group", "reason": "creation failed"}],
    }
    assert renderers._jira_sync_entry(pending_without_proposals, "rule.base:other") is entry
    resolution = renderers.render_resolution_guide(
        {
            "violations": [
                {
                    "rule": "rule.base:other",
                    "total_components": 1,
                    "all_components": ["component"],
                    "uncovered_components": ["component"],
                }
            ]
        },
        pending_without_proposals,
    )
    assert "Pending confirmation for Jira creation" not in resolution

    cells = renderers._sync_component_cells(
        {
            "groups": [
                {"konflux_components": ["component"], "create_url": "https://jira/one"},
                {"konflux_components": ["component"], "create_url": "https://jira/two"},
            ]
        },
        "component",
    )
    assert cells[1] == "https://jira/one"


def test_tooling_and_detail_fallback_branches_render():
    details = [f"detail-{index}" for index in range(16)]
    detail_data = {
        "violation_data": {
            "violations_by_rule": {
                "rule": {
                    "violation_code": "rule",
                    "detail_label": "detail",
                    "semantic_violations": [{"detail": detail, "components": ["component"]} for detail in details],
                }
            }
        }
    }
    coverage = {
        "violations": [
            {
                "rule": "rule",
                "total_components": 1,
                "all_components": ["component"],
                "uncovered_components": ["component"],
                "coverage": "not_covered",
            }
        ]
    }
    rendered = renderers.render_key_takeaways(
        coverage,
        analysis.AnalysisResult(total_violations=1),
        {("rule", "component"): 1},
        tooling_health_data={"tools": [{"name": "tool", "health": {"status": "error"}}]},
        violations_yaml_data=detail_data,
        component_link_base="https://konflux.example/components",
    )
    assert "+1 more details" in rendered
    assert "Next steps" in rendered

    fifteen_detail_data = {
        "violation_data": {
            "violations_by_rule": {
                "rule": {
                    "violation_code": "rule",
                    "detail_label": "detail",
                    "semantic_violations": [
                        {"detail": f"detail-{index}", "components": ["component"]} for index in range(15)
                    ],
                }
            }
        }
    }
    assert "+1 more details" not in renderers.render_key_takeaways(
        coverage,
        analysis.AnalysisResult(total_violations=1),
        {("rule", "component"): 1},
        violations_yaml_data=fifteen_detail_data,
    )

    class _FalseOnThirdCheck(dict):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._truthiness = iter((True, True, False))

        def __bool__(self):
            return next(self._truthiness)

    problem_without_health_details = renderers.render_key_takeaways(
        coverage,
        analysis.AnalysisResult(total_violations=1),
        {("rule", "component"): 1},
        tooling_health_data=_FalseOnThirdCheck({"tools": [{"name": "tool", "health": {"status": "error"}}]}),
        violations_yaml_data=detail_data,
    )
    assert "workflow is failing" in problem_without_health_details
    resolution = renderers.render_resolution_guide(
        coverage,
        {"violations": []},
        detail_lookup={("rule", "component"): [f"detail-{index}" for index in range(15)]},
    )
    assert "detail-14" in resolution and "+0 more" not in resolution

    class _TruthinessSequenceDict(dict):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._truthiness = iter((True, True, False))

        def __bool__(self):
            return next(self._truthiness)

    healthy_without_data = renderers.render_key_takeaways(
        {},
        analysis.AnalysisResult(total_violations=0),
        {},
        tooling_health_data=_TruthinessSequenceDict({"tools": [{"health": {"status": "healthy"}}]}),
    )
    assert "no tooling health data was collected" in healthy_without_data


def test_expiring_merge_request_without_effective_date_uses_insufficient_bucket():
    violation = {
        "rule": "rule-no-mr-date",
        "coverage": "fully_covered",
        "all_components": ["component"],
        "uncovered_components": [],
        "open_merge_requests": [{"mr_components": ["component"]}],
        "exception_expiry": {"is_permanent": False, "earliest_expiry": "2026-09-30"},
        "exception_details_by_component": [{"component": "component", "effective_until": "2026-09-01"}],
    }
    buckets = renderers._compute_violation_buckets(
        {"violations": [violation]},
        analysis.AnalysisResult(total_violations=1),
        {("rule-no-mr-date", "component"): 1},
        upcoming_release_date="2026-10-01",
    )
    assert buckets["expiring_mr_insufficient"]
