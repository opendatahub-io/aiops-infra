from __future__ import annotations

from remedy_matchers import (
    chain,
    find_false_alerts,
    make_alias_matcher,
    make_fallback_matcher,
    make_rule_code_matcher,
    make_symptom_matcher,
    sanitize_query,
)


def test_matcher_factories_and_chain():
    violations = [{"id": "rule.code", "conforma_rule_codes": ["rule.code"], "aliases": ["friendly"], "symptoms": ["A long symptom message"]}]
    fallback = [{"rule_id": "rule__code", "rule_name": "Rule"}]
    assert sanitize_query("deny: Rule\nCode") == "rule code"
    assert make_rule_code_matcher(violations)("rule.code") is not None
    assert make_alias_matcher(violations)("friendly") is not None
    assert make_symptom_matcher(violations)("long symptom") is not None
    assert make_fallback_matcher(fallback)("rule.code") is not None
    assert chain([lambda _: None, make_alias_matcher(violations)])("friendly") is not None


def test_false_alert_filtering():
    alerts = [{"conforma_rule_codes": ["rule.code"], "applies_to": "component"}, {"conforma_rule_codes": ["other"]}]
    assert find_false_alerts(alerts, "rule.code", "component") == [alerts[0]]
    assert find_false_alerts(alerts, "rule.code", "other") == []
