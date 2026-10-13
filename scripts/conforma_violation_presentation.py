"""Shared deterministic presentation for Conforma violations."""

from __future__ import annotations

from urllib.parse import unquote, urlsplit


def build_semantic_detail_lookup(
    violations_yaml_data: dict,
) -> tuple[dict[tuple[str, str], list[str]], dict[str, str]]:
    """Build the canonical semantic-detail lookup used by guides and Jira."""
    detail_lookup: dict[tuple[str, str], list[str]] = {}
    detail_labels: dict[str, str] = {}
    by_rule_data = violations_yaml_data.get("violation_data", {}).get("violations_by_rule", {})
    for rule_key, rule_info in by_rule_data.items():
        base_code = rule_info.get("violation_code", rule_key.split(":")[0])
        detail_label = rule_info.get("detail_label", "")
        if detail_label:
            detail_labels[base_code] = detail_label
        for semantic_violation in rule_info.get("semantic_violations", []):
            detail = semantic_violation.get("detail", "")
            if not detail:
                continue
            for component in semantic_violation.get("components", []):
                values = detail_lookup.setdefault((base_code, component), [])
                if detail not in values:
                    values.append(detail)
    return detail_lookup, detail_labels


def normalize_semantic_detail(detail: str) -> str:
    """Return the stable title form of a semantic detail.

    HTTP(S) details are reduced to their final non-empty path component. Values
    that are not usable URLs remain unchanged so identifiers and host-only URLs
    retain their original meaning.
    """
    if not isinstance(detail, str):
        return str(detail)
    parsed = urlsplit(detail)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return detail
    path_parts = [part for part in parsed.path.split("/") if part]
    return unquote(path_parts[-1]) if path_parts else detail


def normalize_semantic_details(details: list[str] | tuple[str, ...] = ()) -> list[str]:
    """Normalize and stable-deduplicate semantic details for display."""
    return list(dict.fromkeys(normalize_semantic_detail(detail) for detail in details if detail))


def format_semantic_source_details(details: list[str] | tuple[str, ...] = ()) -> str:
    """Return raw semantic details for complete Jira/source provenance."""
    return ", ".join(dict.fromkeys(detail for detail in details if detail))


def format_violation_title(rule: str, semantic_details: list[str] | tuple[str, ...] = ()) -> str:
    """Return the canonical violation title used by reports and Jira."""
    unique_details = normalize_semantic_details(semantic_details)
    suffix = f" ({', '.join(unique_details)})" if unique_details else ""
    return f"{rule}{suffix}"


def format_violation_source_details(
    descriptions: list[str] | tuple[str, ...] = (),
    messages: list[str] | tuple[str, ...] = (),
    solution: str = "",
) -> str:
    """Return the canonical source-report detail block used by reports and Jira."""
    lines: list[str] = []
    if descriptions:
        lines.extend(["**Description** (from source report):", *(f"- {value}" for value in descriptions), ""])
    if messages:
        lines.extend(["**Message** (from source report):", *(f"- {value}" for value in messages), ""])
    if solution:
        lines.extend([f"**Solution** (from source report): {solution}", ""])
    return "\n".join(lines).rstrip()
