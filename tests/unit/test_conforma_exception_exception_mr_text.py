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


def test_commit_message_omits_optional_fields_when_not_provided():
    result = text.build_commit_message("rule", [], "rhoai-3.5", "2026-10-01")

    assert "Components: " in result
    assert "Policy file:" not in result
    assert "Risk:" not in result
    assert "Remediation:" not in result
    assert "RHOAIENG:" not in result
    assert "Reference:" not in result
    assert "Spreadsheet:" not in result


def test_mr_body_supports_no_components_or_references():
    result = text.build_mr_body("rule", [], "rhoai-3.5", "2026-10-01")

    assert "### Components" in result
    assert "### References" not in result
    assert "| **Policy file** | `N/A` |" in result


def test_mr_body_includes_each_reference_independently():
    result = text.build_mr_body("rule", ["component"], "rhoai-3.5", "2026-10-01", reference_url="reference")

    assert "- `component`" in result
    assert "- **PSX/Reference**: reference" in result
    assert "RHOAIENG:" not in result
    assert "Spreadsheet:" not in result


def test_mr_body_includes_spreadsheet_without_other_references():
    result = text.build_mr_body("rule", ["component"], "rhoai-3.5", "2026-10-01", spreadsheet_url="sheet")

    assert "- **Spreadsheet**: sheet" in result
    assert "RHOAIENG:" not in result
    assert "PSX/Reference:" not in result


def test_titles_support_empty_environment_and_vendor():
    assert text.build_mr_title("rule", "3.5", "") == "[RHOAI] Conforma exception: rule for 3.5"
    assert text.build_mr_title_consolidated("rule", [{"version": "3.5"}], "", "vendor").startswith(
        "[vendor] [RHOAI]"
    )


def test_exception_text_consolidated_builders_cover_single_and_multiple_versions():
    one = [{"version": "3.5", "components": ["a"], "effective_until": "2026-10-01"}]
    many = one + [{"version": "3.6", "components": ["b"], "effective_until": "2026-11-01"}]
    assert "3.5" in text.build_mr_title_consolidated("rule", one, "prod")
    assert "3.5..3.6" in text.build_mr_title_consolidated("rule", many, "prod")
    assert "3.6" in text.build_commit_message_consolidated("rule", many, target_file="policy.yaml")
    assert "3.5" in text.build_mr_body_consolidated("rule", many, reference_url="https://example")


def test_consolidated_commit_message_includes_all_optional_fields():
    versions = [
        {"version": "3.5", "components": ["a", "b"], "effective_until": "2026-10-01"},
        {"version": "3.6", "components": [], "effective_until": "2026-11-01"},
    ]
    result = text.build_commit_message_consolidated(
        "rule",
        versions,
        rhoaieng_url="rhoaieng",
        reference_url="reference",
        spreadsheet_url="spreadsheet",
        target_file="policy.yaml",
        exception_risk="risk",
        exception_remediation="fix",
    )

    assert "Add conforma exception: rule (3.5, 3.6)" in result
    assert "Policy file: policy.yaml" in result
    assert "Risk: risk" in result
    assert "Remediation: fix" in result
    assert "3.5:" in result and "Components: a, b" in result
    assert "3.6:" in result and "Components: " in result
    assert "RHOAIENG: rhoaieng" in result
    assert "Reference: reference" in result
    assert "Spreadsheet: spreadsheet" in result


def test_consolidated_commit_message_omits_optional_fields():
    result = text.build_commit_message_consolidated(
        "rule", [{"version": "3.5", "components": ["a"], "effective_until": "2026-10-01"}]
    )

    assert "Policy file:" not in result
    assert "Risk:" not in result
    assert "Remediation:" not in result
    assert "RHOAIENG:" not in result
    assert "Reference:" not in result
    assert "Spreadsheet:" not in result


def test_consolidated_body_supports_empty_versions_and_references():
    result = text.build_mr_body_consolidated("rule", [], target_file=None)

    assert result.startswith("## Exception: `rule` for ")
    assert "| **Policy file** | `N/A` |" in result
    assert "### References" not in result


def test_consolidated_body_includes_each_reference_independently():
    versions = [{"version": "3.5", "components": [], "effective_until": "2026-10-01"}]
    result = text.build_mr_body_consolidated("rule", versions, spreadsheet_url="spreadsheet")

    assert "### `3.5`" in result
    assert "**Components**:" in result
    assert "- **Spreadsheet**: spreadsheet" in result
    assert "RHOAIENG:" not in result
    assert "PSX/Reference:" not in result


def test_consolidated_body_includes_rhoaieng_reference():
    versions = [{"version": "3.5", "components": ["component"], "effective_until": "2026-10-01"}]

    result = text.build_mr_body_consolidated("rule", versions, rhoaieng_url="rhoaieng")

    assert "- **RHOAIENG**: rhoaieng" in result
