"""Tests for the optional C14 adjudication safety boundary."""

import json
import runpy
import sys

import pytest

import conforma_jira_adjudication_ops as mod


def _evidence(**overrides):
    result = {
        "classification": "possible_conforma_related",
        "component_match": True,
        "version_match": True,
        "missing_evidence": [],
        "ticket": {"key": "RHOAIENG-1"},
        "violation": {"rule": "r"},
    }
    result.update(overrides)
    return result


def test_provider_response_is_strictly_validated():
    response = mod.validate_provider_response(
        {
            "decision": "violation",
            "confidence": "high",
            "evidence_references": ["summary"],
            "reasons": "matches",
        }
    )
    assert response["decision"] == "violation"
    with pytest.raises(ValueError, match="invalid adjudication decision"):
        mod.validate_provider_response({"decision": "yes", "confidence": "high", "evidence_references": []})


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ([], "adjudication response must be a mapping"),
        ({"decision": "violation", "confidence": "maybe", "evidence_references": []}, "invalid adjudication confidence"),
        ({"decision": "violation", "confidence": "high"}, "evidence_references must be a list of strings"),
        (
            {"decision": "violation", "confidence": "high", "evidence_references": ["summary", 3]},
            "evidence_references must be a list of strings",
        ),
    ],
)
def test_provider_response_rejects_invalid_shape_and_fields(response, message):
    with pytest.raises(ValueError, match=message):
        mod.validate_provider_response(response)


def test_provider_response_normalizes_optional_fields_and_values():
    response = mod.validate_provider_response(
        {
            "decision": "general",
            "confidence": "medium",
            "evidence_references": [],
            "matched_rule": "rule",
            "matched_component": "component",
            "matched_release": "release",
            "reasons": 42,
            "missing_evidence_acknowledged": 1,
        }
    )
    assert response == {
        "decision": "general",
        "confidence": "medium",
        "matched_rule": "rule",
        "matched_component": "component",
        "matched_release": "release",
        "evidence_references": [],
        "reasons": "42",
        "missing_evidence_acknowledged": True,
    }


def test_provider_disabled_is_explicit():
    result = mod.adjudicate_candidate(_evidence())
    assert result["status"] == "insufficient_evidence"
    assert result["reason"] == "provider_disabled"


def test_non_conforma_candidate_is_not_applicable():
    evidence = _evidence(classification="general")
    assert mod.adjudicate_candidate(evidence) == {"status": "not_applicable", "evidence": evidence}


def test_successful_adjudication_passes_complete_payload_to_provider():
    received = {}

    def provider(payload):
        received.update(payload)
        return {"decision": "violation", "confidence": "high", "evidence_references": ["ticket"]}

    evidence = _evidence(
        rule_match=True,
        label_match=False,
        release_relevance="current",
        component_evidence=["component evidence"],
        version_evidence=["version evidence"],
    )
    result = mod.adjudicate_candidate(evidence, provider)

    assert result["status"] == "adjudicated_violation"
    assert result["evidence"] is evidence
    assert received == {
        "ticket": {"key": "RHOAIENG-1"},
        "violation": {"rule": "r"},
        "deterministic_evidence": {
            "component_match": True,
            "version_match": True,
            "rule_match": True,
            "label_match": False,
            "release_relevance": "current",
            "missing_evidence": [],
            "component_evidence": ["component evidence"],
            "version_evidence": ["version evidence"],
        },
    }


def test_uncertain_decision_is_insufficient_even_with_high_confidence():
    result = mod.adjudicate_candidate(
        _evidence(),
        lambda payload: {"decision": "uncertain", "confidence": "high", "evidence_references": []},
    )
    assert result["status"] == "insufficient_evidence"
    assert result["reason"] == "low_confidence_or_uncertain"


def test_non_violation_decision_is_blocked_by_deterministic_gate():
    result = mod.adjudicate_candidate(
        _evidence(),
        lambda payload: {"decision": "general", "confidence": "high", "evidence_references": []},
    )
    assert result["status"] == "insufficient_evidence"
    assert result["reason"] == "deterministic_gate_not_satisfied"


def test_provider_cannot_override_missing_gate():
    result = mod.adjudicate_candidate(
        _evidence(version_match=False),
        lambda payload: {"decision": "violation", "confidence": "high", "evidence_references": []},
    )
    assert result["status"] == "insufficient_evidence"
    assert result["reason"] == "deterministic_gate_not_satisfied"


def test_provider_failure_and_low_confidence_are_not_matches():
    failed = mod.adjudicate_candidate(_evidence(), lambda payload: (_ for _ in ()).throw(RuntimeError("offline")))
    low = mod.adjudicate_candidate(
        _evidence(),
        lambda payload: {"decision": "violation", "confidence": "low", "evidence_references": []},
    )
    assert failed["status"] == "insufficient_evidence"
    assert low["status"] == "insufficient_evidence"


def test_main_prints_normalized_provider_response(monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "conforma_jira_adjudication_ops.py",
            "--response",
            json.dumps({"decision": "unrelated", "confidence": "low", "evidence_references": []}),
        ],
    )

    mod.main()

    assert json.loads(capsys.readouterr().out) == {
        "decision": "unrelated",
        "confidence": "low",
        "matched_rule": None,
        "matched_component": None,
        "matched_release": None,
        "evidence_references": [],
        "reasons": "",
        "missing_evidence_acknowledged": False,
    }


def test_module_entry_point_runs_main(monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "conforma_jira_adjudication_ops.py",
            "--response",
            json.dumps({"decision": "general", "confidence": "medium", "evidence_references": []}),
        ],
    )

    runpy.run_path(mod.__file__, run_name="__main__")

    assert json.loads(capsys.readouterr().out)["decision"] == "general"
