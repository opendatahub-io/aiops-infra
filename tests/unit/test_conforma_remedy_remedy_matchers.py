from __future__ import annotations

from unittest.mock import Mock

from remedy_matchers import (
    chain,
    find_false_alerts,
    make_alias_matcher,
    make_fallback_matcher,
    make_rule_code_matcher,
    make_symptom_matcher,
    sanitize_query,
)


def test_sanitize_query_removes_prefix_quotes_and_whitespace():
    assert sanitize_query("  'WARNING: Rule Code'  ") == "rule code"
    assert sanitize_query("WARNING: Rule\r\nCode") == "rule code"
    assert sanitize_query('deny: "Rule Code"') == "rule code"
    assert sanitize_query("failure: already normalized") == "already normalized"


def test_rule_code_matcher_matches_id_and_conforma_code_and_returns_none():
    violations = [
        {"id": "Rule.Code", "conforma_rule_codes": ["other.code"]},
        {"id": "second", "conforma_rule_codes": ["Conforma.Code"]},
        {"id": "empty"},
    ]
    matcher = make_rule_code_matcher(violations)

    assert matcher("rule.code").id == "Rule.Code"
    assert matcher("conforma.code").id == "second"
    assert matcher("missing") is None


def test_alias_matcher_matches_case_insensitively_and_returns_none():
    matcher = make_alias_matcher([{"id": "rule", "aliases": ["Friendly"]}, {"id": "empty"}])

    assert matcher("friendly").id == "rule"
    assert matcher("not-an-alias") is None


def test_symptom_matcher_requires_long_query_and_supports_both_containment_directions():
    matcher = make_symptom_matcher([{"id": "short", "symptoms": ["A very long symptom"]}, {"id": "empty"}])

    assert matcher("short") is None
    assert matcher("very long symptom").id == "short"
    assert matcher("a very long symptom with extra context").id == "short"
    assert matcher("unrelated long query") is None


def test_fallback_matcher_normalizes_dots_and_returns_none():
    matcher = make_fallback_matcher([{"rule_id": "rule__code", "rule_name": "Rule"}, {"rule_id": "exact"}])

    assert matcher("rule.code").id == "rule__code"
    assert matcher("rule__code").id == "rule__code"
    assert matcher("missing") is None


def test_chain_stops_at_first_result_and_handles_empty_chain():
    first = Mock(return_value=Mock(id="first"))
    second = Mock(return_value=Mock(id="second"))
    never = Mock(return_value=Mock(id="never"))

    assert chain([lambda _: None, first, second, never])("query").id == "first"
    assert chain([])("query") is None
    first.assert_called_once_with("query")
    second.assert_not_called()
    never.assert_not_called()


def test_false_alert_filtering():
    alerts = [
        {"conforma_rule_codes": ["rule.code"], "applies_to": "component"},
        {"conforma_rule_codes": ["rule.code"]},
        {"conforma_rule_codes": ["rule.code"], "applies_to": "other"},
        {"conforma_rule_codes": ["other"]},
    ]
    assert find_false_alerts(alerts, "rule.code", "component") == [alerts[0], alerts[1]]
    assert find_false_alerts(alerts, "rule.code", "other") == [alerts[1], alerts[2]]
    assert find_false_alerts(alerts, "rule.code") == alerts[:3]
