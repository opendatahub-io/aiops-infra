from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from remedy_result import MatchResult


def test_match_result_normalizes_all_catalog_fields_and_is_frozen():
    catalog = MatchResult.from_catalog(
        {
            "id": "rule",
            "title": "Rule",
            "description": "Description",
            "type": "failure",
            "classification": {"typical_owner": "team"},
            "fix_steps": [{"action": "fix"}],
            "exception_context": {"ticket": "RHOAI-1"},
            "aliases": ["alias"],
            "symptoms": ["symptom"],
            "conforma_rule_codes": ["rule.code"],
        }
    )

    assert catalog == MatchResult(
        id="rule",
        title="Rule",
        description="Description",
        source="catalog",
        type="failure",
        classification={"typical_owner": "team"},
        fix_steps=({"action": "fix"},),
        exception_context={"ticket": "RHOAI-1"},
        aliases=("alias",),
        symptoms=("symptom",),
        conforma_rule_codes=("rule.code",),
    )
    with pytest.raises(FrozenInstanceError):
        catalog.id = "changed"


def test_match_result_catalog_defaults_missing_optional_fields():
    assert MatchResult.from_catalog({"id": "rule"}) == MatchResult(
        id="rule", title="", description="", source="catalog"
    )


def test_match_result_normalizes_all_fallback_fields_and_defaults():
    fallback = MatchResult.from_fallback(
        {
            "rule_id": "rule",
            "rule_name": "Rule",
            "description": "Description",
            "policy_type": "policy",
            "collections": ["collection"],
        }
    )
    assert fallback == MatchResult(
        id="rule",
        title="Rule",
        description="Description",
        source="fallback",
        rule_name="Rule",
        policy_type="policy",
        collections=("collection",),
    )
    assert MatchResult.from_fallback({"rule_id": "minimal"}) == MatchResult(
        id="minimal", title="", description="", source="fallback"
    )
