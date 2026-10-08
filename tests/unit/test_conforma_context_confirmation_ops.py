"""Tests for shared context-confirmation helpers."""

from __future__ import annotations

import runpy
from urllib.parse import parse_qs, urlparse

import pytest

import conforma_context_confirmation_ops as mod


def test_jira_url_contains_expected_filter_and_jql():
    url = mod.build_conforma_violation_jira_url("3.6 GA RHOAI RELEASE")
    assert (
        url
        == "https://redhat.atlassian.net/issues?filter=118431&jql=labels%20in%20(conforma-violation)%20and%20%22Target%20Version%5BVersion%20Picker%20(multiple%20versions)%5D%22%20%3D%20%223.6%20GA%20RHOAI%20RELEASE%22"
    )
    query = parse_qs(urlparse(url).query)
    assert query["filter"] == ["118431"]
    assert query["jql"] == [
        'labels in (conforma-violation) and "Target Version[Version Picker (multiple versions)]" = "3.6 GA RHOAI RELEASE"'
    ]


def test_jira_url_escapes_quotes_and_spaces():
    url = mod.build_conforma_violation_jira_url('3.6 "special" RELEASE')
    assert parse_qs(urlparse(url).query)["jql"] == [
        'labels in (conforma-violation) and "Target Version[Version Picker (multiple versions)]" = "3.6 \\\"special\\\" RELEASE"'
    ]


@pytest.mark.parametrize("target_version", ["", "\n3.6 GA RELEASE"])
def test_jira_url_rejects_invalid_target_version(target_version):
    with pytest.raises(ValueError):
        mod.build_conforma_violation_jira_url(target_version)


def test_render_table_escapes_markdown_cells():
    table = mod.render_context_confirmation_table([{"label": "Field|name", "value": "a|b\nc"}])
    assert "| **Field\\|name** | a\\|b<br>c |" in table


def test_render_table_rejects_missing_label_or_value():
    with pytest.raises(ValueError, match="non-empty label"):
        mod.render_context_confirmation_table([{"label": "", "value": "x"}])
    with pytest.raises(ValueError, match="has no value"):
        mod.render_context_confirmation_table([{"label": "Field"}])


def test_upsert_replaces_existing_row():
    table = "| Field | Value |\n|---|---|\n| **A** | old |"
    assert mod.upsert_context_confirmation_row(table, "A", "new").endswith("| **A** | new |")


def test_upsert_rejects_empty_label_and_appends_without_footer():
    with pytest.raises(ValueError, match="row label is required"):
        mod.upsert_context_confirmation_row("", "", "value")
    result = mod.upsert_context_confirmation_row("| Field | Value |", "A", "new")
    assert result.endswith("| **A** | new |")


def test_upsert_inserts_before_source_footer():
    table = "| Field | Value |\n|---|---|\n*Source: test*"
    result = mod.upsert_context_confirmation_row(table, "A", "new")
    assert result.splitlines()[-2] == "| **A** | new |"


def test_validate_table_reports_missing_row():
    errors = mod.validate_context_confirmation_table(
        "| Field | Value |\n|---|---|", [{"label": "A", "value": "B"}]
    )
    assert errors == ["Confirmation display is missing or mismatches row: A"]


def test_validate_table_accepts_matching_row():
    table = mod.render_context_confirmation_table([{"label": "A", "value": "B"}])
    assert mod.validate_context_confirmation_table(table, [{"label": "A", "value": "B"}]) == []


def test_cli_url_command(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["conforma_context_confirmation_ops.py", "jira-url", "--target-version", "3.6 GA RELEASE"])
    assert mod.main() == 0
    assert "https://redhat.atlassian.net/issues" in capsys.readouterr().out


def test_module_entry_point(monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv", ["conforma_context_confirmation_ops.py", "jira-url", "--target-version", "3.6 GA RELEASE"]
    )
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("conforma_context_confirmation_ops", run_name="__main__")
    assert exit_info.value.code == 0
    assert "3.6%20GA%20RELEASE" in capsys.readouterr().out
