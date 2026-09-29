from __future__ import annotations

import guide_renderers as renderers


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
