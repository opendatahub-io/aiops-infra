"""Shared Conforma context-confirmation table and Jira search helpers."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from urllib.parse import quote

JIRA_ISSUES_URL = "https://redhat.atlassian.net/issues"
JIRA_FILTER_ID = "118431"
JIRA_LABEL = "conforma-violation"
JIRA_TARGET_VERSION_FIELD = "Target Version[Version Picker (multiple versions)]"
JIRA_ROW_LABEL = "conforma-violation JIRAs for this release"


def _require_target_version(target_version: str) -> str:
    raw_value = str(target_version or "")
    if not raw_value.strip():
        raise ValueError("Jira Target Version is required to build the Conforma violation search URL")
    if any(char in raw_value for char in "\r\n"):
        raise ValueError("Jira Target Version must not contain newline characters")
    return raw_value.strip()


def build_conforma_violation_jql(target_version: str) -> str:
    """Build the tenant-wide JQL for one exact Jira Target Version."""
    value = _require_target_version(target_version)
    escaped = value.replace('\\', '\\\\').replace('"', '\\"')
    return f'labels in ({JIRA_LABEL}) and "{JIRA_TARGET_VERSION_FIELD}" = "{escaped}"'


def build_conforma_violation_jira_url(target_version: str) -> str:
    """Build a clickable Jira search URL for Conforma violation tickets."""
    jql = build_conforma_violation_jql(target_version)
    return f"{JIRA_ISSUES_URL}?filter={JIRA_FILTER_ID}&jql={quote(jql, safe='())')}"


def escape_markdown_cell(value: object) -> str:
    """Escape a value for one Markdown table cell."""
    text = str(value)
    return text.replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")


def render_context_confirmation_table(rows: Sequence[Mapping[str, object]]) -> str:
    """Render ordered context-confirmation rows as a Markdown table."""
    lines = ["| Field | Value |", "|-------|-------|"]
    for row in rows:
        label = str(row.get("label", "")).strip()
        if not label:
            raise ValueError("Context-confirmation rows require a non-empty label")
        if "value" not in row:
            raise ValueError(f"Context-confirmation row has no value: {label}")
        lines.append(f"| **{escape_markdown_cell(label)}** | {escape_markdown_cell(row['value'])} |")
    return "\n".join(lines)


def upsert_context_confirmation_row(table: str, label: str, value: str) -> str:
    """Replace one table row by label, or append it before the table footer."""
    if not label.strip():
        raise ValueError("Context-confirmation row label is required")
    replacement = f"| **{escape_markdown_cell(label)}** | {escape_markdown_cell(value)} |"
    lines = table.splitlines()
    prefix = f"| **{escape_markdown_cell(label)}** |"
    for index, line in enumerate(lines):
        if line.startswith(prefix):
            lines[index] = replacement
            return "\n".join(lines)
    insertion = len(lines)
    for index, line in enumerate(lines):
        if line.startswith("*Source:"):
            insertion = index
            break
    lines.insert(insertion, replacement)
    return "\n".join(lines)


def validate_context_confirmation_table(table: str, rows: Sequence[Mapping[str, object]]) -> list[str]:
    """Return deterministic errors for missing or mismatched table rows."""
    errors: list[str] = []
    for row in rows:
        label = str(row.get("label", "")).strip()
        expected = f"| **{escape_markdown_cell(label)}** | {escape_markdown_cell(row.get('value', ''))} |"
        if expected not in table.splitlines():
            errors.append(f"Confirmation display is missing or mismatches row: {label}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and validate Conforma context-confirmation values")
    subparsers = parser.add_subparsers(dest="command", required=True)
    url_parser = subparsers.add_parser("jira-url", help="Build a Conforma violation Jira search URL")
    url_parser.add_argument("--target-version", required=True)
    args = parser.parse_args()
    print(json.dumps({"url": build_conforma_violation_jira_url(args.target_version)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
