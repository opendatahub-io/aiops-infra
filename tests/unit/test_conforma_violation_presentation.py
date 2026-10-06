"""Contract tests for shared Conforma violation presentation."""

from __future__ import annotations

import conforma_violation_presentation as presentation


def test_format_violation_title_deduplicates_details_stably():
    assert presentation.format_violation_title("rule.x", ["package-a", "package-a", "package-b"]) == (
        "rule.x (package-a, package-b)"
    )


def test_format_violation_title_preserves_rule_without_details():
    assert presentation.format_violation_title("rule.x") == "rule.x"


def test_format_violation_source_details_matches_resolution_guide_sections():
    assert presentation.format_violation_source_details(
        descriptions=["Description"],
        messages=["Message"],
        solution="Solution",
    ) == (
        "**Description** (from source report):\n"
        "- Description\n\n"
        "**Message** (from source report):\n"
        "- Message\n\n"
        "**Solution** (from source report): Solution"
    )


def test_format_violation_source_details_is_empty_without_source_fields():
    assert presentation.format_violation_source_details() == ""
