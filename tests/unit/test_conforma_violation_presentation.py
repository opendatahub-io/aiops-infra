"""Contract tests for shared Conforma violation presentation."""

from __future__ import annotations

import conforma_violation_presentation as presentation


def test_build_semantic_detail_lookup_is_component_specific_and_stable():
    data = {
        "violation_data": {
            "violations_by_rule": {
                "rule.a:suffix": {
                    "violation_code": "rule.a",
                    "detail_label": "artifact",
                    "semantic_violations": [
                        {"detail": "first", "components": ["component-a"]},
                        {"detail": "second", "components": ["component-b"]},
                        {"detail": "first", "components": ["component-a"]},
                    ],
                }
            }
        }
    }
    lookup, labels = presentation.build_semantic_detail_lookup(data)
    assert lookup == {
        ("rule.a", "component-a"): ["first"],
        ("rule.a", "component-b"): ["second"],
    }
    assert labels == {"rule.a": "artifact"}


def test_build_semantic_detail_lookup_handles_empty_and_unknown_components():
    lookup, labels = presentation.build_semantic_detail_lookup(
        {"violation_data": {"violations_by_rule": {"rule.a": {"semantic_violations": []}}}}
    )
    assert lookup == {}
    assert labels == {}


def test_format_violation_title_deduplicates_details_stably():
    assert presentation.format_violation_title("rule.x", ["package-a", "package-a", "package-b"]) == (
        "rule.x (package-a, package-b)"
    )


def test_normalize_semantic_detail_reduces_http_url_to_filename():
    assert (
        presentation.normalize_semantic_detail("https://registry.npmjs.org/pnpm/-/pnpm-11.22.0.tgz")
        == "pnpm-11.22.0.tgz"
    )
    assert presentation.normalize_semantic_detail("https://example.test/a/b/file.tar.xz?sha=abc#part") == "file.tar.xz"
    assert presentation.normalize_semantic_detail("05b555b38483c65d") == "05b555b38483c65d"


def test_normalize_semantic_detail_preserves_pathless_and_non_http_values():
    assert presentation.normalize_semantic_detail("https://example.test") == "https://example.test"
    assert presentation.normalize_semantic_detail("ftp://example.test/a/file") == "ftp://example.test/a/file"
    assert presentation.normalize_semantic_detail("https://example.test/a/%E2%9C%93") == "✓"


def test_normalize_semantic_detail_stringifies_non_string_values():
    assert presentation.normalize_semantic_detail(123) == "123"


def test_normalize_semantic_details_deduplicates_after_url_normalization():
    assert presentation.normalize_semantic_details(
        ["https://one.test/a/item", "item", "https://two.test/b/item", ""]
    ) == ["item"]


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
