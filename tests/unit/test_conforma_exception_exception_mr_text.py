from __future__ import annotations

import exception_mr_text as text


def test_exception_text_builders_cover_optional_fields():
    commit = text.build_commit_message(
        "rule", ["component"], "rhoai-3.5", "2026-10-01", "rhoaieng", "reference", "sheet", "policy.yaml", "risk", "fix"
    )
    assert "Policy file: policy.yaml" in commit and "RHOAIENG: rhoaieng" in commit
    body = text.build_mr_body("rule", ["component"], "rhoai-3.5", "2026-10-01", "rhoaieng", "reference", "sheet", "policy.yaml")
    assert "### References" in body
    assert text.build_mr_title("rule", "3.5", "prod", "vendor").startswith("[vendor] [prod]")


def test_exception_text_consolidated_builders_cover_single_and_multiple_versions():
    one = [{"version": "3.5", "components": ["a"], "effective_until": "2026-10-01"}]
    many = one + [{"version": "3.6", "components": ["b"], "effective_until": "2026-11-01"}]
    assert "3.5" in text.build_mr_title_consolidated("rule", one, "prod")
    assert "3.5..3.6" in text.build_mr_title_consolidated("rule", many, "prod")
    assert "3.6" in text.build_commit_message_consolidated("rule", many, target_file="policy.yaml")
    assert "3.5" in text.build_mr_body_consolidated("rule", many, reference_url="https://example")
