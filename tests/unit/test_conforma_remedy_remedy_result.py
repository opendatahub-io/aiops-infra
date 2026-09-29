from __future__ import annotations

from remedy_result import MatchResult


def test_match_result_normalizes_catalog_and_fallback_entries():
    catalog = MatchResult.from_catalog({"id": "rule", "title": "Rule", "aliases": ["alias"], "fix_steps": [{"action": "fix"}]})
    assert catalog.source == "catalog"
    assert catalog.aliases == ("alias",)
    fallback = MatchResult.from_fallback({"rule_id": "rule", "rule_name": "Rule", "collections": ["collection"]})
    assert fallback.source == "fallback"
    assert fallback.collections == ("collection",)
